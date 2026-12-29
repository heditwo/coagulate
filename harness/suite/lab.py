import fcntl
import hashlib
import json
import math
import os
import secrets
import subprocess
import sys
from contextlib import contextmanager

from harness.config import render
from harness.project_lock import lock_project
from .records import read_json
from .coverage.recording import check_sessions, session
from .coverage.report import check_gaps, report_data
from .results import EVIDENCE_VERSION, same_input, suite_comparison
from .scenario import CACHE, HARNESS, HERE

AGENTS = CACHE / "suite"
PROJECT = "coagulate-testsuite"
REQUIRED_SEED_SITES = frozenset({
    "net/minecraft/world/level/levelgen/RandomSupport",
    "net/minecraft/world/level/Level",
    "net/minecraft/server/commands/SpreadPlayersCommand",
})


@contextmanager
def run_folder(stamp):
    # Cache sync can replace a live recording with its older copy from another host.
    work = CACHE / "scratch/testsuite/runs" / stamp
    target = AGENTS / "runs" / stamp
    target.parent.mkdir(parents=True, exist_ok=True)
    work.mkdir(parents=True)
    print(target, flush=True)
    try:
        yield work
    finally:
        for report in work.glob("*/report.json"):
            try:
                data = read_json(report.read_text())
            except ValueError:
                continue
            if not isinstance(data, dict):
                continue
            data["run"] = str(target / report.parent.name)
            report.write_text(json.dumps(data, indent=1))
        work.rename(target)


def require_lock(name):
    lock = lock_project(name)
    if lock is None:
        raise RuntimeError(f"Compose project {name} is busy")
    return lock


@contextmanager
def lab(out, coverage, self_test, image=None, real_client=False):
    with (AGENTS / "lab.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        # Older checkouts use lab.lock, but a cache sync can replace its inode.
        with require_lock(PROJECT + "-suite"), project(out, coverage, self_test, image, real_client) as env:
            yield env


@contextmanager
def project(out, coverage, self_test, image, real_client):
    with require_lock(PROJECT):
        env, compose = prepare_project(out, coverage, self_test, image, real_client)
    try:
        # Each orchestrator takes the project lock for its own scenario.
        yield env
    finally:
        with require_lock(PROJECT):
            subprocess.run([*compose, "down", "-v"], env=env, check=True)
    if coverage:
        check_recordings(out / "record")
        subprocess.run([sys.executable, "-m", "harness.suite.coverage.report", out / "record"], check=True)
        check_coverage(out / "record", EVIDENCE_VERSION)


def prepare_project(out, coverage, self_test, image, real_client):
    secret = HARNESS / ".secrets/rcon_password"
    secret.parent.mkdir(mode=0o700, exist_ok=True)
    if not secret.exists() or not secret.stat().st_size:
        secret.write_text(secrets.token_urlsafe(32))
        secret.chmod(0o644)
    subprocess.run([HARNESS.parent / "tools/oracles/determinism/build.sh", out], check=True)
    opts = ["-Dmax.bg.threads=1", "-javaagent:/suite/agent.jar=/evidence"]
    mounts = [f"{out}/agent.jar:/suite/agent.jar:ro", "${COAGULATE_SUITE_EVIDENCE}:/evidence"]
    if coverage:
        subprocess.run([sys.executable, "-m", "harness.suite.coverage.prepare"], check=True)
        opts.insert(0, "-javaagent:/suite/jacoco.jar=output=tcpserver,address=127.0.0.1,includes=net.minecraft.*")
        mounts += [f"{AGENTS}/jacoco.jar:/suite/jacoco.jar:ro",
                   f"{AGENTS}/jacococli.jar:/suite/cli.jar:ro", f"{out}/record:/record"]
        (out / "record").mkdir()
    cases = out / "cases"
    cases.mkdir()
    target = os.path.normpath("/scenarios/" + os.path.relpath(cases, HARNESS / "scenarios"))
    runner = {"volumes": [f"{cases}:{target}:ro"], "mem_limit": "512m"}
    driver = "harness.diff.runner"
    if real_client:
        driver = "harness.suite.real_client"
        runner.update(image="coagulate-lab/vanilla-client:local", mem_limit="2g", cpus=4,
                      shm_size="256m",
                      tmpfs=["/tmp:exec,mode=1777", "/var/lib/xkb:mode=1777"])
        runner["volumes"] += [f"{HERE}:/lab/harness/suite:ro", f"{CACHE}/client/26.4.1:/mc:ro",
                              f"{HARNESS}/config:/lab/harness/config:ro",
                              f"{HARNESS}/vanilla_client:/lab/harness/vanilla_client:ro"]
    runner["entrypoint"] = ["timeout", "--kill-after=10s", "${COAGULATE_SUITE_LANE_SECONDS:-600}",
                            "python3", "-m", driver]
    override = out / "lab.json"
    override.write_text(json.dumps({"services": {
        "java-ref": {"volumes": mounts, "mem_limit": "2g"},
        "diff-proxy-java-ref": {"mem_limit": "256m"},
        "diff-proxy-coagulate": {"mem_limit": "256m"},
        "mocksession": {"mem_limit": "128m"},
        "coagulate": {"image": image or f"{PROJECT}/coagulate:local", "environment": {"COAGULATE_TEST_SEED": "1"}},
        "diff-runner": runner,
    }}))
    env = dict(os.environ, COAGULATE_LAB_CONFIG=render.render("default"), COMPOSE_PROJECT_NAME=PROJECT,
               COAGULATE_SUITE_EVIDENCE=str(out),
               COAGULATE_JAVA_EXTRA_OPTS=" ".join(opts),
               COMPOSE_FILE=f"{HARNESS}/compose.yaml:{override}")
    compose = ["docker", "compose", "--profile", "diff"]
    try:
        if not self_test and not image:
            subprocess.run([*compose, "build", "coagulate"], env=env, check=True)
        if not self_test:
            identity = subprocess.check_output(["docker", "image", "inspect", "--format", "{{.Id}}",
                                                image or f"{PROJECT}/coagulate:local"], text=True)
            (out / "candidate.txt").write_text(identity)
            print("Coagulate:", identity.strip())
        return env, compose
    except BaseException:
        subprocess.run([*compose, "down", "-v"], env=env, check=True)
        raise


def check_recordings(directory):
    expected = {path.stem for path in (directory.parent / "cases").glob("*.json")}
    paths = list(directory.glob("*.exec"))
    recorded = {path.stem for path in paths}
    if not expected or expected != recorded:
        raise ValueError(f"Missing or unexpected JaCoCo recordings: {sorted(expected ^ recorded)}")
    return check_sessions(paths)


def recording_digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def check_coverage(directory, evidence_version=4):
    sessions = check_recordings(directory)
    if evidence_version >= 5:
        for path in directory.glob("*.exec"):
            driver = read_json((directory.parent / path.stem / "driver.json").read_text())
            if driver.get("recording_sha256") != recording_digest(path):
                raise ValueError(f"JaCoCo recording differs from the dump for {path.stem}")
    for name in ("coverage.xml", "summary.json", "gaps.csv", "index.html"):
        path = directory / name
        if not path.is_file() or not path.stat().st_size:
            raise ValueError(f"Missing or empty coverage report: {name}")
    summary, gaps = report_data(directory, sessions)
    check_gaps(directory, gaps)
    if not same_input(read_json((directory / "summary.json").read_text()), summary):
        raise ValueError("Coverage summary differs from the JaCoCo XML report")


def agent_sites(folder, self_test, verify_agent, restart=False, *, joined=False):
    sites = {p.name: p.read_text().splitlines() for p in (folder / "evidence").glob("sites-*.txt")}
    required = REQUIRED_SEED_SITES
    if joined:
        required = required | {"net/minecraft/server/level/PlayerSpawnFinder"}
    expected = 2 if self_test and not verify_agent else 1
    if restart:
        expected *= 2
    if len(sites) != expected or not all(
            required.issubset(run) and len(set(run)) == len(run) for run in sites.values()):
        raise ValueError(f"Missing seed agent evidence in {folder}")
    if verify_agent:
        stock, seeded = (read_json((folder / name).read_text()) for name in ("stock.json", "seeded.json"))
        if any(opt.startswith("-javaagent:") for opt in stock) or seeded != stock + ["-javaagent:/suite/agent.jar=/evidence"]:
            raise ValueError("Invalid stock or seeded JVM options")
    return sites


def lane_seconds(scenario):
    steps = scenario["steps"]
    base = 600 if scenario.get("client") == "vanilla" else 300
    delays = sum(step.get("settle", 0) + step.get("sleep", 0) + step.get("wait_ticks", 0) / 20 for step in steps)
    return base + 2 * len(steps) + math.ceil(delays)


def execute(out, scenario, env, self_test, verify_agent=False, coverage=False):
    path = out / "cases" / (scenario["name"] + ".json")
    path.write_text(json.dumps(scenario))
    folder = out / scenario["name"]
    driver = "harness.suite.verify_agent" if verify_agent else "harness.diff.orchestrate"
    if coverage:
        driver = "harness.suite.coverage.driver"
    if scenario.get("restart"):
        driver = "harness.suite.restart"
    cmd = [sys.executable, "-m", driver, path, "--out", folder]
    if self_test:
        cmd.append("--self")
    folder.mkdir()
    evidence = out / (".evidence-" + scenario["name"])
    evidence.mkdir()
    env = dict(env, COAGULATE_SUITE_EVIDENCE=str(evidence), COAGULATE_SUITE_LANE_SECONDS=str(lane_seconds(scenario)))
    with (out / "lab.log").open("a") as log:
        result = subprocess.run(cmd, env=env, stdout=log, stderr=subprocess.STDOUT)
        evidence.rename(folder / "evidence")
        driver_record = {"exit_code": result.returncode}
        if EVIDENCE_VERSION >= 10:
            driver_record["barrier"] = "suite" if scenario.get("client") == "vanilla" else "harness"
        (folder / "driver.json").write_text(json.dumps(driver_record))
        sites = agent_sites(folder, self_test, verify_agent, scenario.get("restart", False),
                            joined=any("join" in step for step in scenario["steps"]))
        (folder / "agent-sites.json").write_text(json.dumps(sites))
        if coverage:
            recording = out / "record" / f"{scenario['name']}.exec"
            if not recording.is_file() or not recording.stat().st_size:
                raise RuntimeError("Missing or empty JaCoCo recording")
            session(recording)
            driver_record["recording_sha256"] = recording_digest(recording)
            (folder / "driver.json").write_text(json.dumps(driver_record))
    case = folder / scenario["name"]
    if not same_input(read_json((case / "scenario.json").read_text()), scenario):
        raise ValueError("The harness used a different scenario")
    report_path = folder / "report.json"
    report = read_json(report_path.read_text())
    diffs, passed = suite_comparison(report, scenario["name"], self_test=self_test, version=EVIDENCE_VERSION)
    if passed and not result.returncode:
        report["evidence_version"] = EVIDENCE_VERSION
        report_path.write_text(json.dumps(report, indent=2))
    return case, diffs, result.returncode or int(not passed)
