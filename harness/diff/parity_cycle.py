"""Measure a fresh stratified sample of the main parity map."""

import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import time
import traceback

from harness.diff import parity_lab, parity_map, parity_sample, parity_schedule
from harness.suite import batch_reads, parity_report


def write(path, data):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data, indent=2, allow_nan=False) + "\n")
    temp.replace(path)


def verify_binary(image, digest):
    result = subprocess.check_output(["docker", "run", "--rm", "--network", "none", "--pull", "never",
                                      "--entrypoint", "sha256sum", image, "/usr/local/bin/coagulate"],
                                     text=True, timeout=60)
    if result.split() != [digest, "/usr/local/bin/coagulate"]:
        raise ValueError("candidate binary differs from the main build")


def run(out, commit, deadline):
    problem = parity_lab.orchestrate.output_folder_problem(out)
    if problem:
        raise ValueError(problem)
    started = datetime.now(timezone.utc)
    out.mkdir()
    parity_lab.PROJECT = "coagulate-harness-cycle"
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
    batches = parity_schedule.queues(selected, seed, unsupported=unsupported)
    write(out / "unsupported.json", unsupported)
    write(out / "planned.json", {key: len(parts) for key, parts in batches.items()})
    statuses = {}
    batch_errors = 0
    stopped = "queues_exhausted"
    for number, (queue, index, probes) in enumerate(parity_schedule.schedule(batches)):
        if time.time() >= deadline:
            stopped = "deadline"
            break
        if shutil.disk_usage(out).free < 15 * 1024**3:
            stopped = "disk_space"
            break
        folder = out / f"{number:04d}"
        print(folder, queue, index, len(probes), flush=True)
        try:
            lanes, diffs, image = parity_lab.run(probes, folder)
            if image is None:
                raise ValueError("no running candidate image")
            if image not in verified:
                verify_binary(image, digest)
                verified.add(image)
            report = parity_map.batch_report(probes, lanes, diffs)
            report["candidate_image_id"] = image
            write(folder / "batch.json", report)
            write(folder / "parity.json", report["parity"])
            batch_reads.check_roster(folder, probes, image)
            batch = {row["id"]: row["status"] for row in report["parity"]}
        except (*parity_lab.LAB_ERRORS, subprocess.TimeoutExpired, TypeError, AttributeError, StopIteration) as error:
            batch_errors += len(probes)
            write(out / f"{number:04d}-error.json", {"queue": queue, "index": index,
                  "probes": [probe["id"] for probe in probes], "error": str(error),
                  "type": type(error).__name__, "traceback": traceback.format_exc()})
            continue
        if statuses.keys() & batch.keys():
            raise RuntimeError("repeated batch probe")
        statuses.update(batch)
    if not any(status != "missing" for status in statuses.values()):
        raise RuntimeError("no candidate evidence; keep the previous report")
    latest, sample = parity_sample.report(commit, seed, populations, selected, statuses)
    unstarted = len(selected) - len(unsupported) - len(statuses) - batch_errors
    if unstarted < 0 or (stopped == "queues_exhausted" and unstarted):
        raise RuntimeError("Scheduled probe counts disagree with the sample")
    latest["missing_by_reason"] = {
        "unsupported": len(unsupported),
        "batch_error": batch_errors,
        "unstarted": unstarted,
        "incomplete_evidence": sum(status == "missing" for status in statuses.values()),
    }
    latest.update(candidate_sha256=digest, started_at=started.isoformat(), stop_reason=stopped,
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
