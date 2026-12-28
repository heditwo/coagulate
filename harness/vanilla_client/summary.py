"""Check that the client run produced each required lane and screenshot comparison."""

from datetime import datetime
import json
from pathlib import Path
import re
import sys

from harness.joinkit.wire import offline_uuid
from harness.suite.records import read_json

VIEWS = ("start", "walk", "look", "inventory", "chat", "break_and_place")


def persistence_errors(folder: Path, username: str) -> list[str]:
    errors = []
    log = folder / "server.log"
    if not log.is_file() or not log.stat().st_size:
        errors.append("missing server log")
    else:
        failures = re.findall(r"Cannot save (?:files|player data):", log.read_text(errors="replace"))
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
        except (OSError, ValueError, TypeError, KeyError, IndexError):
            errors.append(f"missing or invalid {name}")
    return errors


def summarize(run: Path, labels: list[str], status: int) -> dict:
    summary = {"run": str(run), "servers": {}, "compare": {}, "status": status}
    for label in labels:
        report = run / label / "report.json"
        if not report.is_file():
            summary["servers"][label] = {"ok": False, "errors": ["missing report"]}
            continue
        data = json.loads(report.read_text())
        username = data.get("username")
        errors = (persistence_errors(report.parent, username) if isinstance(username, str) and username
                  else ["missing player name"])
        summary["servers"][label] = {
            "ok": data["ok"] and data["server"] == label and not errors,
            "failed_steps": [s["step"] for s in data["steps"] if not s["ok"]],
            "errors": data["errors"] + errors,
            "log_warnings": len(data.get("log", {}).get("warnings_and_errors", [])),
            "disconnects": data.get("log", {}).get("disconnect_lines", []),
            "resources": data.get("resources"),
        }
    if "java-ref" in labels and len(labels) > 1:
        for view in VIEWS:
            for suffix in ("", "-no-hud"):
                name = f"fixed-{view}{suffix}"
                item = run / f"compare-{name}.json"
                summary["compare"][name] = (json.loads(item.read_text()) if item.is_file()
                                            else {"similar": False, "missing": item.name})
    summary["ok"] = (status == 0 and bool(labels) and all(s["ok"] for s in summary["servers"].values())
                     and all(c.get("similar") for c in summary["compare"].values()))
    return summary


if __name__ == "__main__":
    folder = Path(sys.argv[1])
    result = summarize(folder, [lane.split(":")[1] for lane in sys.argv[3:]], int(sys.argv[2]))
    text = json.dumps(result, indent=2)
    (folder / "report.json").write_text(text + "\n")
    print(text)
    sys.exit(int(not result["ok"]))
