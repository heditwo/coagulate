"""Measure a fresh stratified sample of the main parity map."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import time

from harness.diff import parity_lab, parity_map, parity_sample, parity_schedule
from harness.suite import batch_reads, parity_report


def write(path, data):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data, indent=2) + "\n")
    temp.replace(path)


def verify_binary(image, digest):
    result = subprocess.check_output(["docker", "run", "--rm", "--network", "none", "--pull", "never",
                                      "--entrypoint", "sha256sum", image, "/usr/local/bin/coagulate"], text=True)
    if result.split() != [digest, "/usr/local/bin/coagulate"]:
        raise ValueError("candidate binary differs from the main build")


def run(out, commit, deadline):
    out.mkdir()
    parity_lab.PROJECT = "coagulate-harness-cycle"
    os.environ["COAGULATE_MOCKSESSION_DIR"] = str(out / "mocksession")
    (out / "mocksession").mkdir()
    binary = Path(parity_lab.orchestrate.HARNESS) / "coagulate/bin/coagulate"
    digest = hashlib.sha256(binary.read_bytes()).hexdigest()
    write(out / "candidate.json", {"commit": commit, "sha256": digest})
    verified = set()
    seed = secrets.randbits(53)
    selected, populations = parity_sample.draw(parity_report.all_probes(), parity_sample.SAMPLE_SIZE, seed)
    write(out / "selection.json", {"seed": seed, "populations": populations, "probes": selected})
    batches = parity_schedule.queues(selected, seed)
    write(out / "planned.json", {key: len(parts) for key, parts in batches.items()})
    paths = []
    for number, (queue, index, probes) in enumerate(parity_schedule.schedule(batches)):
        if time.time() >= deadline or shutil.disk_usage(out).free < 15 * 1024**3:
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
            paths.append(folder / "parity.json")
        except parity_lab.LAB_ERRORS as error:
            write(out / f"{number:04d}-error.json", {"queue": queue, "index": index, "error": str(error)})
    if not paths:
        raise RuntimeError("no candidate evidence; keep the previous report")
    outcomes = parity_report.outcomes(paths)
    statuses = {key: row["status"] for key, row in outcomes.items()}
    latest, sample = parity_sample.report(commit, seed, populations, selected, statuses)
    write(out / "sample.json", sample)
    write(out / "latest.json", latest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("commit")
    parser.add_argument("deadline", type=int)
    args = parser.parse_args()
    run(args.out, args.commit, args.deadline)
