"""Measure a fresh stratified sample of the main parity map."""

import argparse
import fcntl
import threading
from collections import Counter
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import ExitStack, contextmanager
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
from tempfile import mkdtemp
import time
import traceback

from harness.diff import parity_cells, parity_lab, parity_map, parity_sample, parity_schedule
from harness.project_lock import lock_folder
from harness.joinkit import decoders
from harness.suite import batch_reads, block_pads, parity_report
from harness.suite.parity_map import TIMED_BLOCK_VARIANTS
from harness.suite.records import same_input

# A batch adds a vanilla JVM (1 GiB heap, about 1.3 GiB in all), a Coagulate server and three proxies. A
# production build can take 7 GiB beside the lab (the x570 hung for five hours on 2027-01-01), so a second or
# third lane starts only with 6 GiB available; a lone lane needs 3 GiB.
MIN_AVAILABLE_KIB = 3 * 1024**2
PARALLEL_AVAILABLE_KIB = 6 * 1024**2
# A lane in its first two minutes has not yet used its memory: each such lane reserves 1.5 GiB more.
YOUNG_LANE_SECONDS = 120
YOUNG_LANE_KIB = 3 * 1024**2 // 2
# No more parity lanes than this on the machine, smoke and cycle together.
MAX_LANES = 3
# Above one runnable task per logical CPU, new lanes compete with running ones for the CPU (#7078, #7107).
MAX_LOAD_PER_CPU = 1.0


def available_memory_kib():
    for line in Path("/proc/meminfo").read_text().splitlines():
        if line.startswith("MemAvailable:"):
            _, value, unit = line.split()
            if unit == "kB" and value.isdecimal():
                return int(value)
            break
    raise ValueError("Cannot read MemAvailable in KiB")


def lane_lock_path(project):
    folder = Path(lock_folder()) / "parity-lanes"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / f"{project}.lock"


@contextmanager
def lane_lock(project, started=None):
    """Held while a batch runs, so the smoke and the cycle see each other's lanes (reviewer #7712)."""
    path = lane_lock_path(project)
    with path.open("a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        os.utime(path)
        if started is not None:
            started.set()
        yield


def try_admission():
    """The admission lock, or None when another process holds it: one process at a time checks the memory and
    starts a lane, so two cannot start on the same reading. It never blocks (reviewer #7793)."""
    handle = (lane_lock_path("probe").parent / "admission").open("a")
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        handle.close()
        return None
    return handle


def dirty_path(project):
    return lane_lock_path(project).with_suffix(".dirty")


def finish_lane(out, project):
    parity_lab.finish_project(out, project)
    dirty_path(project).unlink(missing_ok=True)


def running_lanes():
    """The parity lanes that run a batch on this machine now, in any cycle or smoke process, and how many of
    them started less than YOUNG_LANE_SECONDS ago."""
    count = young = 0
    for path in lane_lock_path("probe").parent.glob("*.lock"):
        with path.open("a") as handle:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                count += 1
                young += time.time() - path.stat().st_mtime < YOUNG_LANE_SECONDS
            else:
                fcntl.flock(handle, fcntl.LOCK_UN)
                # A project whose shutdown failed twice may still run its services (reviewer #7844).
                count += path.with_suffix(".dirty").exists()
    return count, young


def capacity_problem(running=running_lanes):
    """Why a new lane cannot start now, or None."""
    try:
        available = available_memory_kib()
    except (OSError, ValueError) as error:
        return f"cannot measure available memory: {error}"
    lanes, young = running()
    if lanes >= MAX_LANES:
        return f"{lanes} lanes running, at most {MAX_LANES}"
    need = (PARALLEL_AVAILABLE_KIB if lanes else MIN_AVAILABLE_KIB) + young * YOUNG_LANE_KIB
    if available < need:
        return f"{available} KiB available, need {need} KiB with {lanes} lanes running ({young} starting)"
    load, cpus = os.getloadavg()[0], os.cpu_count() or 1
    if load > MAX_LOAD_PER_CPU * cpus:
        return f"load {load:.1f} on {cpus} CPUs"
    return None


def ready_for_batch(deadline, running=running_lanes):
    waiting = False
    while time.time() < deadline:
        reason = capacity_problem(running)
        if reason is None:
            if time.time() >= deadline:
                return False
            if waiting:
                print("Resuming: the lab has room", flush=True)
            return True
        if not waiting:
            print(f"Waiting for the lab: {reason}", flush=True)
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
        if source.name == "parity.json" and source.parent == rejected.parent:
            # batch.json keeps the same reads; an unverified marker in results would count as evidence.
            try:
                if os.path.samestat(identity, source.lstat()):
                    source.unlink()
            except FileNotFoundError:
                pass
            except OSError as failure:
                error.add_note(f"Cannot withdraw {source}: {failure}")


def write_checked_batch(folder, report, probes, image):
    # A recursive scan of results must not find unverified parity.json files.
    pending = Path(mkdtemp(dir=folder.parent.parent, prefix=".pending-batch-"))
    batch = pending / "batch.json"
    parity = pending / "parity.json"
    try:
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
    except Exception as error:
        try:
            if any(pending.iterdir()):
                # Evidence that could not be moved stays outside results.
                error.add_note(f"Kept unmoved evidence in {pending}")
            else:
                pending.rmdir()
        except OSError as failure:
            error.add_note(f"Cannot clean up {pending}: {failure}")
        raise
    try:
        shutil.rmtree(pending)
    except OSError as failure:
        # Both files are published; a leftover staging folder must not withdraw the verified batch.
        print(f"Cannot clean up {pending}: {failure}", flush=True)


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


def run_batch(out, number, scheduled, project, digest, verified, deadline, started=None):
    # The lane stays counted until its services are down, also after a failed shutdown (reviewer #7795).
    with lane_lock(project, started):
        result = _run_batch(out, number, scheduled, project, digest, verified, deadline)
        if result is not None and result[2] is None and (out / f"{number:04d}-error.json").exists():
            try:
                parity_lab.finish_project(out, project)
            except parity_lab.LAB_ERRORS as error:
                # Its services may still run: the lane counts until a later cleanup brings the project down.
                dirty_path(project).touch()
                print(f"{project}: shutdown after batch {number:04d} failed: {error}", flush=True)
        return result


def _run_batch(out, number, scheduled, project, digest, verified, deadline):
    queue, index, probes = scheduled
    folder = out / f"{number:04d}"
    print(folder, queue, index, len(probes), project, flush=True)
    diffs = []
    try:
        compact = probes[0]["registry"] == "block" and probes[0]["variant"] in TIMED_BLOCK_VARIANTS
        if compact:
            parity_lab.validate_block_inputs(probes, probes[0]["variant"])
            probes = block_pads.compact_batch(probes)
            write(out / f"{number:04d}-layout.json", [{"id": p["id"], "pos": p["pos"]} for p in probes])
        execution = deepcopy(probes)
        if time.time() >= deadline:
            # Another worker can finish a later slot: the reader needs to know why this one is empty.
            write(out / f"{number:04d}-skipped.json", {"queue": queue, "index": index,
                  "probes": [probe["id"] for probe in scheduled[2]], "reason": "deadline"})
            return None
        lanes, diffs, image = parity_lab.run(execution, folder, compact=compact, project=project, build=not verified)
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
        write(out / f"{number:04d}-error.json", {"queue": queue, "index": index,
              "probes": [probe["id"] for probe in probes], "error": str(error),
              "type": type(cause).__name__, "traceback": traceback.format_exc(),
              "run_errors": run_errors(diffs)})
        return {}, {probe["id"]: {"reason": "batch_error"} for probe in probes}, None
    return batch, incomplete, parity_cells.batch_counts(folder)


def run_schedule(out, ordered, digest, deadline, projects):
    # The coordinator alone assigns slots. No batch waits in the pool behind another batch.
    available = list(reversed(projects))
    verified = {project: set() for project in projects}
    pending = {}
    results = {}
    stopped = "queues_exhausted"

    def collect():
        nonlocal stopped
        done, _ = wait(pending, return_when=FIRST_COMPLETED)
        for future in done:
            number, project = pending.pop(future)
            available.append(project)
            result = future.result()
            if result is None:
                stopped = "deadline"
            else:
                results[number] = result

    with ExitStack() as stack:
        for project in projects:
            lock = parity_lab.orchestrate.lock_project(project)
            if lock is None:
                raise RuntimeError(f"Cycle project is busy: {project}")
            stack.enter_context(lock)
            (out / "mocksession" / project).mkdir()
        # Join the workers before cleanup, and keep every lock until its project is down.
        for project in projects:
            stack.callback(finish_lane, out, project)
        pool = stack.enter_context(ThreadPoolExecutor(max_workers=len(projects)))
        for number, scheduled in enumerate(ordered):
            if not available:
                collect()
            # Wait without the admission lock, then check again under it: a long wait in one process must not
            # hold another past its own deadline (reviewer #7793).
            admitted = None
            while stopped != "deadline" and admitted is None:
                if not ready_for_batch(deadline):
                    stopped = "deadline"
                    break
                admitted = try_admission()
                if admitted is not None and capacity_problem() is not None:
                    admitted.close()
                    admitted = None
                if admitted is None:
                    time.sleep(1)
            if admitted is None:
                break
            with admitted:
                if shutil.disk_usage(out).free < 15 * 1024**3:
                    stopped = "disk_space"
                    break
                project = available.pop()
                started = threading.Event()
                future = pool.submit(run_batch, out, number, scheduled, project, digest, verified[project], deadline,
                                     started)
                pending[future] = number, project
                # Until the new lane holds its lock, another process would not count it.
                while not started.wait(1) and not future.done():
                    pass
        while pending:
            collect()
    return results, stopped


def run(out, commit, deadline):
    problem = parity_lab.orchestrate.output_folder_problem(out)
    if problem:
        raise ValueError(problem)
    started = datetime.now(timezone.utc)
    out.mkdir()
    workers = int(os.environ.get("COAGULATE_CYCLE_WORKERS", "3"))
    prefix = os.environ.get("COAGULATE_CYCLE_PROJECT_PREFIX", parity_lab.CYCLE_PROJECT)
    size = int(os.environ.get("COAGULATE_CYCLE_SIZE", parity_sample.SAMPLE_SIZE))
    allocation = os.environ.get("COAGULATE_CYCLE_ALLOCATION", "proportional")
    seed = int(os.environ["COAGULATE_CYCLE_SEED"]) if "COAGULATE_CYCLE_SEED" in os.environ else secrets.randbits(53)
    if workers < 1 or not prefix or not 0 <= seed < 2**53:
        raise ValueError("Invalid cycle worker count, project prefix or seed")
    if math.isfinite(deadline):
        os.environ["COAGULATE_CYCLE_DEADLINE"] = str(deadline)
    (out / "mocksession").mkdir()
    binary = Path(parity_lab.orchestrate.HARNESS) / "coagulate/bin/coagulate"
    digest = hashlib.sha256(binary.read_bytes()).hexdigest()
    write(out / "candidate.json", {"commit": commit, "sha256": digest})
    plan = parity_report.all_probes()
    runnable_only = os.environ.get("COAGULATE_CYCLE_RUNNABLE_ONLY") == "1"
    if runnable_only:
        # The smoke set measures Coagulate, not coverage: it draws only probes that have a runner.
        plan = [row for row in plan if parity_schedule.runnable(row)]
    selected, populations = parity_sample.draw(plan, size, seed, allocation)
    metadata = {"seed": seed, "allocation": allocation, "sample_size": size, "runnable_only": runnable_only}
    write(out / "selection.json", {**metadata, "populations": populations, "probes": selected})
    unsupported = {}
    batches = parity_schedule.queues(deepcopy(selected), seed, unsupported=unsupported, compact=True)
    ordered = parity_schedule.checked_schedule(selected, batches, unsupported)
    write(out / "schedule.json", [{"queue": queue, "index": index, "probes": [row["id"] for row in rows]}
                                  for queue, index, rows in ordered])
    write(out / "unsupported.json", unsupported)
    write(out / "planned.json", {key: len(parts) for key, parts in batches.items()})
    statuses = {}
    cell_batches = []
    missing = {key: {"reason": "unsupported"} for key in unsupported}
    for number, (_, _, probes) in enumerate(ordered):
        for probe in probes:
            missing[probe["id"]] = {"reason": "unstarted", "batch": number}
    # blocks_report publishes an empty cache while it loads. Finish loading before starting threads.
    decoders.blocks_report()
    projects = [f"{prefix}-{i + 1}" for i in range(min(workers, len(ordered)))]
    results, stopped = run_schedule(out, ordered, digest, deadline, projects) if projects else ({}, "queues_exhausted")
    for number in sorted(results):
        batch, incomplete, cells = results[number]
        if statuses.keys() & batch.keys():
            raise RuntimeError("repeated batch probe")
        statuses.update(batch)
        if cells:
            cell_batches.append(([row["class"] for row in ordered[number][2]], cells))
        for key, detail in incomplete.items():
            missing[key].update(detail)
        for key, status in batch.items():
            if status != "missing":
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
    latest.update(**metadata, cycle_id=out.resolve().parent.name, candidate_sha256=digest,
                  started_at=started.isoformat(), stop_reason=stopped,
                  unsupported=len(unsupported), verified_rows=len(statuses))
    latest["cells"] = parity_cells.cycle_score(out, cell_batches)
    write(out / "sample.json", sample)
    write(out / "latest.json", latest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("commit")
    parser.add_argument("deadline", type=int)
    args = parser.parse_args()
    run(args.out, args.commit, args.deadline)
