import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from harness.vanilla_client import summary

COMPARISON = json.dumps({"similar": True, "same_size": True, "tiles": 1200, "changed_tiles": 0,
                         "masked_fraction": 0.25, "changed_fraction": 0, "changed_tile_fraction": 0})


class SummaryTest(unittest.TestCase):
    def saved_profile(self, folder, username="smoke"):
        profile = {"name": username, "uuid": str(summary.offline_uuid(username))}
        (folder / "whitelist.json").write_text(json.dumps([profile]))
        (folder / "usercache.json").write_text(json.dumps([profile | {"expiresOn": "2027-01-01 12:00:00 +0000"}]))
        (folder / "server.log").write_text(f"{username} joined the game")

    def test_save_errors_and_profile_contents(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            self.saved_profile(folder)
            (folder / "server.log").write_text("Cannot save files: Invalid argument\nCannot save player data: error")
            self.assertEqual(summary.persistence_errors(folder, "smoke"), ["2 server save errors"])
            for name in ("whitelist.json", "usercache.json"):
                self.saved_profile(folder)
                path = folder / name
                for text in (path.read_text().replace("smoke", "wrong"), "[]", "{"):
                    path.write_text(text)
                    self.assertIn(name, summary.persistence_errors(folder, "smoke")[0])

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.report = self.lane("java-ref")

    def lane(self, label, online=True):
        folder = self.root / label
        folder.mkdir()
        self.saved_profile(folder)
        names = ("allow_player join window fix_world view view_no_hud walk_forward look_around inventory "
                 "chat emote msg chain break_block place_block final").split()
        if online:
            names.insert(0, "register_player")
        server = "java-ref" if label == "java-ref-2" else label
        data = {"server": label, "address": f"{server}:25565", "username": "smoke", "online_mode": online,
                "ok": True, "client_alive_at_end": True, "errors": [], "log": {"disconnect_lines": []},
                "steps": [{"step": name, "ok": True} for name in names]}
        if online:
            data["steps"][0]["status"] = 204
        (folder / "report.json").write_text(json.dumps(data))
        return data

    def check(self, data):
        (self.root / "java-ref/report.json").write_text(json.dumps(data))
        return summary.summarize(self.root, ["java-ref"], 0)

    def test_optional_telemetry_and_direct_connection(self):
        self.assertTrue(self.check(self.report)["ok"])
        offline = self.lane("coagulate", online=False)
        offline.update(address="coagulate:25565", resources={"wall_seconds": 70.8})
        offline["log"]["warnings_and_errors"] = ["warning"]
        (self.root / "coagulate/report.json").write_text(json.dumps(offline))
        result = summary.summarize(self.root, ["coagulate"], 0)
        self.assertTrue(result["ok"])
        self.assertEqual(result["servers"]["coagulate"]["log_warnings"], 1)
        self.assertEqual(result["servers"]["coagulate"]["resources"], offline["resources"])
        self.assertFalse(self.check(self.report | {"online_mode": False})["ok"])

    def test_proxy_requires_one_valid_placement_trace(self):
        self.assertFalse(summary.summarize(self.root, ["java-ref"], 0, traced=True)["ok"])
        self.assertTrue(summary.summarize(self.root, ["java-ref"], 0, traced=False)["ok"])
        data = self.report | {"address": "proxy-java-ref:25565"}
        folder = self.root / "java-ref/traces"
        folder.mkdir()
        self.assertFalse(self.check(self.report)["ok"])
        self.assertFalse(self.check(data)["ok"])
        trace = folder / "one.jsonl"
        trace.write_text("{}")
        self.assertFalse(self.check(data)["ok"])
        with patch.object(summary, "verify_placement") as verify:
            self.assertTrue(self.check(data)["ok"])
            verify.assert_called_once_with(trace, "smoke", server="java-ref", online=True, steps=data["steps"])
            self.assertFalse(summary.summarize(self.root, ["java-ref"], 0, traced=False)["ok"])
            (folder / "two.jsonl").touch()
            self.assertFalse(self.check(data)["ok"])

    def test_exact_step_order_and_flags(self):
        steps = self.report["steps"]
        with patch.dict(steps[0], status=403):
            self.assertFalse(self.check(self.report)["ok"])
        for i, step in enumerate(steps):
            for replacement in ([], [step, step], [{"step": step["step"]}], [step | {"ok": False}],
                                [step | {"ok": 1}], [step | {"ok": "true"}], [None]):
                with self.subTest(step=step["step"], replacement=replacement):
                    changed = steps[:i] + replacement + steps[i + 1:]
                    self.assertFalse(self.check(self.report | {"steps": changed})["ok"])
        for changed in ([], steps[::-1], steps + [{"step": "extra", "ok": True}], None, {}):
            with self.subTest(steps=changed):
                self.assertFalse(self.check(self.report | {"steps": changed})["ok"])

    def test_required_fields_and_contradictory_success(self):
        for key in self.report:
            with self.subTest(missing=key):
                self.assertFalse(self.check({k: v for k, v in self.report.items() if k != key})["ok"])
        for change in ({"server": "coagulate"}, {"address": "proxy-coagulate:25565"}, {"username": "other"},
                       {"online_mode": 1}, {"ok": 1}, {"ok": False}, {"client_alive_at_end": 1},
                       {"client_alive_at_end": False}, {"client_exit_code": 0}, {"errors": {}}, {"log": {}},
                       {"log": None}, {"log": {"disconnect_lines": ""}}, {"log": {"disconnect_lines": ["lost"]}},
                       {"errors": ["exception"]}):
            with self.subTest(change=change):
                self.assertFalse(self.check(self.report | change)["ok"])

    def test_preserves_diagnostics(self):
        self.report["steps"][-1]["ok"] = False
        self.report["errors"].append("exception")
        self.report["log"]["disconnect_lines"].append("lost")
        lane = self.check(self.report)["servers"]["java-ref"]
        self.assertFalse(lane["ok"])
        self.assertEqual(lane["failed_steps"], ["final"])
        self.assertIn("exception", lane["errors"])
        self.assertEqual(lane["disconnects"], ["lost"])

    def test_invalid_summary_inputs(self):
        for labels in ([], ["java-ref", "java-ref"], ["java-ref-2"], ["other"], ["../java-ref"], [None]):
            with self.subTest(labels=labels):
                self.assertFalse(summary.summarize(self.root, labels, 0)["ok"])
        for status in (1, False, 0.0, "0"):
            with self.subTest(status=status):
                self.assertFalse(summary.summarize(self.root, ["java-ref"], status)["ok"])
        self.assertEqual(summary.lane_labels(["java-ref:java-ref", "java-ref:java-ref-2"]), ["java-ref", "java-ref-2"])
        for lane in ("java-ref", "coagulate:java-ref", "java-ref:java-ref:extra", "unknown:unknown"):
            self.assertEqual(summary.lane_labels([lane]), [])

    def test_malformed_reports(self):
        path = self.root / "java-ref/report.json"
        for text in ("{", "null", "[]", '{"ok":false,' + json.dumps(self.report)[1:],
                     json.dumps(self.report | {"value": float("inf")})):
            with self.subTest(text=text):
                path.write_text(text)
                self.assertFalse(summary.summarize(self.root, ["java-ref"], 0)["ok"])

    def test_paired_lanes_require_same_player_and_mode(self):
        labels = ["java-ref", "coagulate"]
        candidate = self.lane("coagulate", online=False)
        for name in summary.summarize(self.root, labels, 0)["compare"]:
            (self.root / f"compare-{name}.json").write_text(COMPARISON)
        self.assertFalse(summary.summarize(self.root, labels, 0)["ok"])
        self.saved_profile(self.root / "coagulate", "other")
        candidate.update(username="other", online_mode=True, steps=self.report["steps"])
        (self.root / "coagulate/report.json").write_text(json.dumps(candidate))
        result = summary.summarize(self.root, labels, 0)
        self.assertTrue(all(lane["ok"] for lane in result["servers"].values()))
        self.assertFalse(result["ok"])

    def test_requires_all_lanes_and_comparisons(self):
        for candidate in ("java-ref-2", "coagulate"):
            with self.subTest(candidate=candidate):
                labels = ["java-ref", candidate]
                self.lane(candidate)
                missing = summary.summarize(self.root, labels, 0)
                self.assertFalse(missing["ok"])
                self.assertEqual(len(missing["compare"]), 12)
                for name in missing["compare"]:
                    (self.root / f"compare-{name}.json").write_text(COMPARISON)
                self.assertTrue(summary.summarize(self.root, labels, 0)["ok"])
                path = self.root / "compare-fixed-walk.json"
                for text in ("{", "[]", "{}", '{"similar":true}', '{"similar":1}', '{"similar":"false"}',
                             '{"similar":false,"similar":true}', '{"similar":true,"same_size":false}'):
                    path.write_text(text)
                    self.assertFalse(summary.summarize(self.root, labels, 0)["ok"])
                path.write_text(COMPARISON)
                (self.root / candidate / "report.json").unlink()
                self.assertFalse(summary.summarize(self.root, labels, 0)["ok"])
                path.unlink()
