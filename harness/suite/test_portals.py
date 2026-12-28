import json
from pathlib import Path
import tempfile
import unittest

from harness.diff.plan import expected
from harness.suite.results import verify
from harness.suite.scenario import CONTROL_REPLIES, authored, compile_case


class PortalTransfer(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.cases = [compile_case(*spec) for spec in authored("fast") if spec[0] == "dimensions"]

    def replay(self, scenario, change, arrival=2):
        for lane in ("java-ref", "coagulate"):
            directory = self.root / lane
            directory.mkdir(exist_ok=True)
            rows = expected(scenario)
            for row in rows:
                row["output"] = "The game time is 37 tick(s)" if row["input"] == "time query gametime" else "ok"
            for step, row in zip(scenario["steps"], rows[-len(scenario["steps"]):], strict=True):
                tick, field = step["note"]
                arrived = tick >= arrival
                if field == "clock":
                    row["output"] = f"The game time is {42 + tick} tick(s)"
                elif field in ("pig_overworld", "pig_end", "pig_nether"):
                    present = arrived != (field == "pig_overworld")
                    row["output"] = "Test passed. Count: 1" if present else "Test failed"
                elif field == "pig_pos":
                    row["output"] = ("Pig has the following entity data: [1.0d, 2.0d, 3.0d]"
                                     if arrived else "No entity was found")
                elif field == "portal":
                    row["output"] = "Test passed"
                elif field == "pig_cooldown":
                    row["output"] = "Pig has the following entity data: 300" if arrived else "No entity was found"
                elif field in ("platform_obsidian", "platform_cleared", "control_changed_corner"):
                    row["output"] = {"platform_obsidian": "Test passed. Count: 25",
                                     "platform_cleared": "Test passed. Count: 75",
                                     "control_changed_corner": "Test failed"}[field]
                elif field in CONTROL_REPLIES:
                    row["output"] = CONTROL_REPLIES[field]
                if (tick, field) in change:
                    row["output"] = change[tick, field]
            data = dict(server=lane, scenario=scenario["name"], steps=rows)
            (directory / "result.json").write_text(json.dumps(data))
        return verify(self.root, scenario, [], 0, False)

    def test_transfer_can_occur_on_different_ticks(self):
        self.assertEqual(len(self.cases), 2)
        for case in self.cases:
            for arrival in (1, 2, 6):
                self.assertEqual(self.replay(case, {}, arrival)["status"], "pass")
            for arrival in (0, 100):
                self.assertEqual(self.replay(case, {}, arrival)["observations_compared"], 0)

    def test_destination_controls_and_local_selectors(self):
        for case in self.cases:
            if "end-portal" in case["name"]:
                invalid = {"platform_obsidian": "Test passed. Count: 24", "platform_cleared": "Test failed",
                           "control_changed_corner": "Test passed. Count: 25"}
            else:
                invalid = {"pig_cooldown": "No entity was found"}
            for key, value in invalid.items():
                result = self.replay(case, {(2, key): value})
                self.assertTrue(result["field"].endswith(".portal_transfer"))
                self.assertEqual(result["observations_compared"], 0)
            step = next(s for s in case["steps"] if s["note"] == [1, "pig_overworld"])
            step["rcon"] = step["rcon"].replace(",distance=0..", "")
            self.assertEqual(self.replay(case, {})["status"], "fail")

    def test_identical_loss_duplication_return_and_missing_position(self):
        for case in self.cases:
            target = "pig_end" if "end-portal" in case["name"] else "pig_nether"
            for change in ({(1, "pig_overworld"): "Test failed"},
                           {(1, target): "Test passed. Count: 1"},
                           {(2, target): "Test passed. Count: 2"},
                           {(3, target): "Test failed", (3, "pig_overworld"): "Test passed. Count: 1",
                            (3, "pig_pos"): "No entity was found"},
                           {(2, "pig_pos"): "No entity was found"},
                           {(2, "pig_pos"): "Pig has the following entity data: [1d, 2d, 3f]"},
                           {(1, "pig_pos"): "Pig has the following entity data: [1d, 2d, 3d]"},
                           {(2, "clock"): "The game time is 43 tick(s)"}):
                with self.subTest(case=case["name"], change=change):
                    result = self.replay(case, change)
                    self.assertEqual((result["status"], result["observations_compared"]), ("fail", 0))
