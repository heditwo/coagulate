"""Check that the client run produced each required lane and screenshot comparison."""

from datetime import datetime
import json
import os
from pathlib import Path
import re
import sys

from harness.joinkit.wire import offline_uuid
from harness.suite.records import read_json
from harness.vanilla_client.compare import similar
from harness.vanilla_client.placement import verify_placement

SERVERS = {"java-ref": "java-ref", "java-ref-2": "java-ref", "coagulate": "coagulate"}
STEPS = ["allow_player", "join", "window", "fix_world", "view", "view_no_hud", "walk_forward", "look_around",
         "inventory", "chat", "emote", "msg", "chain", "break_block", "place_block", "final"]
VIEWS = ("start", "walk", "look", "inventory", "chat", "break_and_place")


def persistence_errors(folder: Path, username: str) -> list[str]:
    errors = []
    log = folder / "server.log"
    try:
        text = log.read_text(errors="replace")
    except OSError:
        text = ""
    if not text.strip():
        errors.append("missing server log")
    else:
        failures = re.findall(r"Cannot save (?:files|player data):", text)
        if failures:
            errors.append(f"{len(failures)} server save errors")
    profile = {"name": username, "uuid": str(offline_uuid(username))}
    for name in ("whitelist.json", "usercache.json"):
        try:
            entries = read_json((folder / name).read_text())
            if name == "usercache.json":
                expiry = entries[0]["expiresOn"]
                datetime.strptime(expiry, "%Y-%m-%d %H:%M:%S %z")
                expected = profile | {"expiresOn": expiry}
            else:
                expected = profile
            if entries != [expected]:
                errors.append(f"unexpected profile in {name}")
        except (OSError, ValueError, TypeError, KeyError, IndexError, RecursionError):
            errors.append(f"missing or invalid {name}")
    return errors


def read_object(path: Path) -> dict:
    data = read_json(path.read_text())
    if not isinstance(data, dict):
        raise ValueError("expected a JSON object")
    return data


def lane_summary(folder: Path, label: str, traced=None) -> tuple[dict, tuple[str, bool, bool] | None]:
    try:
        data = read_object(folder / "report.json")
    except FileNotFoundError:
        return {"ok": False, "errors": ["missing report"]}, None
    except (OSError, ValueError, RecursionError):
        return {"ok": False, "errors": ["invalid report"]}, None

    errors = []
    server = SERVERS[label]
    proxy = data.get("address") == f"proxy-{server}:25565"
    if traced is not None and proxy != traced:
        errors.append("wrong connection mode")
    if not proxy and (folder / "traces").exists():
        errors.append("unexpected traces for a direct connection")
    if data.get("server") != label or data.get("address") not in (f"{server}:25565", f"proxy-{server}:25565"):
        errors.append("wrong server or address")
    username = data.get("username")
    if isinstance(username, str) and re.fullmatch(r"[a-zA-Z0-9_]{1,16}", username):
        errors.extend(persistence_errors(folder, username))
    else:
        errors.append("missing or invalid player name")
    if data.get("ok") is not True:
        errors.append("session did not pass")
    if data.get("client_alive_at_end") is not True or "client_exit_code" in data:
        errors.append("client did not stay alive")
    reported = data.get("errors")
    if isinstance(reported, list) and all(isinstance(error, str) for error in reported):
        errors.extend(reported)
    else:
        errors.append("missing or invalid session errors")

    online = data.get("online_mode")
    if type(online) is not bool:
        errors.append("missing or invalid online mode")
    elif proxy and isinstance(username, str):
        traces = list((folder / "traces").glob("*.jsonl"))
        if len(traces) != 1:
            errors.append("expected exactly one smoke trace")
        else:
            try:
                verify_placement(traces[0], username, server=server, online=online, steps=data.get("steps"))
            except ValueError as error:
                errors.append(f"invalid smoke trace: {error}")
    expected = (["register_player"] if online is True else []) + STEPS
    steps = data.get("steps")
    failed = []
    if not isinstance(steps, list) or not all(isinstance(s, dict) and isinstance(s.get("step"), str) for s in steps):
        errors.append("missing or invalid steps")
    else:
        if [s["step"] for s in steps] != expected:
            errors.append("unexpected step sequence")
        if online is True and steps and (type(steps[0].get("status")) is not int or steps[0]["status"] not in (200, 204)):
            errors.append("invalid registration response")
        failed = [s["step"] for s in steps if s.get("ok") is not True]

    log = data.get("log")
    disconnects = log.get("disconnect_lines") if isinstance(log, dict) else None
    warnings = log.get("warnings_and_errors", []) if isinstance(log, dict) else []
    if not isinstance(disconnects, list) or not all(isinstance(line, str) for line in disconnects):
        errors.append("missing or invalid disconnect log")
        disconnects = []
    if not isinstance(warnings, list) or not all(isinstance(line, str) for line in warnings):
        errors.append("invalid warning log")
        warnings = []
    lane = {"ok": not (errors or failed or disconnects), "failed_steps": failed, "errors": errors,
            "log_warnings": len(warnings), "disconnects": disconnects, "resources": data.get("resources")}
    return lane, (username, online, proxy) if lane["ok"] else None


def summarize(run: Path, labels: list[str], status: int, *, traced=None) -> dict:
    summary = {"run": str(run), "servers": {}, "compare": {}, "status": status, "ok": False}
    if (not isinstance(labels, list) or not all(isinstance(label, str) and label in SERVERS for label in labels)
            or len(set(labels)) != len(labels) or set(labels) not in (
                {"java-ref"}, {"coagulate"}, {"java-ref", "coagulate"}, {"java-ref", "java-ref-2"})):
        summary["errors"] = ["invalid server lanes"]
        return summary
    identities = set()
    for label in labels:
        lane, identity = lane_summary(run / label, label, traced)
        summary["servers"][label] = lane
        if identity is not None:
            identities.add(identity)
    if len(identities) > 1:
        summary["errors"] = ["different player names, online modes or connection modes"]
    if len(labels) == 2:
        for view in VIEWS:
            for suffix in ("", "-no-hud"):
                name = f"fixed-{view}{suffix}"
                item = run / f"compare-{name}.json"
                try:
                    comparison = read_object(item)
                except FileNotFoundError:
                    comparison = {"similar": False, "missing": item.name}
                except (OSError, ValueError, RecursionError):
                    comparison = {"similar": False, "invalid": item.name}
                summary["compare"][name] = comparison
    summary["ok"] = (type(status) is int and status == 0 and not summary.get("errors")
                     and all(s["ok"] for s in summary["servers"].values())
                     and all(c.get("similar") is True and similar(c)
                             for c in summary["compare"].values()))
    return summary


def lane_labels(lanes: list[str]) -> list[str]:
    labels = []
    for lane in lanes:
        server, _, label = lane.partition(":")
        if SERVERS.get(label) != server:
            return []
        labels.append(label)
    return labels


if __name__ == "__main__":
    folder = Path(sys.argv[1])
    result = summarize(folder, lane_labels(sys.argv[3:]), int(sys.argv[2]),
                       traced=os.environ.get("CLIENT_TRACE", "1") != "0")
    text = json.dumps(result, indent=2)
    (folder / "report.json").write_text(text + "\n")
    print(text)
    sys.exit(int(not result["ok"]))
