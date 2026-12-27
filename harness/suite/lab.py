import fcntl
import json
import os
import secrets
import subprocess
import sys
from contextlib import contextmanager

from harness.config import render
from .coverage.recording import check_sessions, session
from .results import EVIDENCE_VERSION, comparison
from .scenario import CACHE, HARNESS, HERE

AGENTS = CACHE / "suite"
PROJECT = "coagulate-testsuite"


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
                data = json.loads(report.read_text())
            except ValueError:
                continue
            if not isinstance(data, dict):
                continue
            data["run"] = str(target / report.parent.name)
            report.write_text(json.dumps(data, indent=1))
        work.rename(target)


@contextmanager
def lab(out, coverage, self_test, image=None, real_client=False):
    with (AGENTS / "lab.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with project(out, coverage, self_test, image, real_client) as env:
            yield env


@contextmanager
def project(out, coverage, self_test, image, real_client):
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
    runner = {"volumes": [f"{cases}:{target}:ro"]}
    if real_client:
        runner.update(image="coagulate-lab/vanilla-client:local", mem_limit="2g", cpus=4,
                      shm_size="256m", entrypoint=["python3", "-m", "harness.suite.real_client"],
                      tmpfs=["/tmp:exec,mode=1777", "/var/lib/xkb:mode=1777"])
        runner["volumes"] += [f"{HERE}:/lab/harness/suite:ro", f"{CACHE}/client/26.4.1:/mc:ro",
                              f"{HARNESS}/vanilla_client:/lab/harness/vanilla_client:ro"]
    override = out / "lab.json"
    override.write_text(json.dumps({"services": {
        "java-ref": {"volumes": mounts},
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
        yield env
    finally:
        subprocess.run([*compose, "down", "-v"], env=env, check=True)
    if coverage:
        check_recordings(out / "record")
        subprocess.run([sys.executable, "-m", "harness.suite.coverage.report", out / "record"], check=True)
        check_coverage(out / "record")


def check_recordings(directory):
    expected = {path.stem for path in (directory.parent / "cases").glob("*.json")}
    paths = list(directory.glob("*.exec"))
    recorded = {path.stem for path in paths}
    if not expected or expected != recorded:
        raise ValueError(f"Missing or unexpected JaCoCo recordings: {sorted(expected ^ recorded)}")
    check_sessions(paths)


def check_coverage(directory):
    check_recordings(directory)
    for name in ("coverage.xml", "summary.json", "gaps.csv", "index.html"):
        path = directory / name
        if not path.is_file() or not path.stat().st_size:
            raise ValueError(f"Missing or empty coverage report: {name}")


def agent_sites(folder, self_test, verify_agent, restart=False):
    sites = {p.name: p.read_text().splitlines() for p in (folder / "evidence").glob("sites-*.txt")}
    expected = 2 if self_test and not verify_agent else 1
    if restart:
        expected *= 2
    if len(sites) != expected or not all(
            any(name.endswith("/RandomSupport") for name in run) for run in sites.values()):
        raise ValueError(f"Missing seed agent evidence in {folder}")
    if verify_agent:
        stock, seeded = (json.loads((folder / name).read_text()) for name in ("stock.json", "seeded.json"))
        if any(opt.startswith("-javaagent:") for opt in stock) or seeded != stock + ["-javaagent:/suite/agent.jar=/evidence"]:
            raise ValueError("Invalid stock or seeded JVM options")
    return sites


def execute(out, scenario, env, self_test, verify_agent=False, coverage=False):
    path = out / "cases" / (scenario["name"] + ".json")
    path.write_text(json.dumps(scenario))
    folder = out / scenario["name"]
    driver = "harness.suite.verify_agent" if verify_agent else "harness.diff.orchestrate"
    if scenario.get("restart"):
        driver = "harness.suite.restart"
    cmd = [sys.executable, "-m", driver, path, "--out", folder]
    if self_test:
        cmd.append("--self")
    folder.mkdir()
    evidence = out / (".evidence-" + scenario["name"])
    evidence.mkdir()
    env = dict(env, COAGULATE_SUITE_EVIDENCE=str(evidence))
    with (out / "lab.log").open("a") as log:
        result = subprocess.run(cmd, env=env, stdout=log, stderr=subprocess.STDOUT)
        evidence.rename(folder / "evidence")
        (folder / "driver.json").write_text(json.dumps({"exit_code": result.returncode}))
        sites = agent_sites(folder, self_test, verify_agent, scenario.get("restart", False))
        (folder / "agent-sites.json").write_text(json.dumps(sites))
        if coverage:
            subprocess.run(["docker", "compose", "exec", "-T", "-u", str(os.getuid()), "java-ref", "java", "-Xmx64m",
                            "-jar", "/suite/cli.jar", "dump", "--address", "127.0.0.1",
                           "--destfile", f"/record/{scenario['name']}.exec"], env=env, check=True,
                           stdout=log, stderr=subprocess.STDOUT)
            recording = out / "record" / f"{scenario['name']}.exec"
            if not recording.is_file() or not recording.stat().st_size:
                raise RuntimeError("Missing or empty JaCoCo recording")
            session(recording)
    case = folder / scenario["name"]
    if json.loads((case / "scenario.json").read_text()) != scenario:
        raise ValueError("The harness used a different scenario")
    report_path = folder / "report.json"
    report = json.loads(report_path.read_text())
    diffs, passed = comparison(report, scenario["name"])
    if passed and not result.returncode:
        report["evidence_version"] = EVIDENCE_VERSION
        report_path.write_text(json.dumps(report, indent=2))
    return case, diffs, result.returncode or int(not passed)
