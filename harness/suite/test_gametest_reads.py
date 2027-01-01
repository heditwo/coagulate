from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from harness.diff import parity_gametests, plan, test_parity_gametests
from harness.joinkit.wire import Tag
from .gametest_reads import check_batch, replay


class ScheduledGameTest(unittest.TestCase):
    def test_rotation_requires_both_scheduled_lanes_and_saves(self):
        row, case, _, result = test_parity_gametests.GameTestProbeTest().lane(2)
        row["class"] = "FunctionGameTestInstance"
        image = "sha256:" + "a" * 64
        slot = {"queue": "gametests/180", "index": 0, "probes": [row["id"]]}
        parity = [row | {"status": "fail", "diffs": 1}]
        empty = Tag("compound", {"DataVersion": Tag("int", 5141), "data": Tag("compound", {})})
        tickets = self.enterContext(patch("harness.suite.gametest_reads.anvil.read_nbt_file", return_value=empty))
        with tempfile.TemporaryDirectory() as root, \
                patch.object(parity_gametests, "manifest_probes", return_value=[row]), \
                patch.object(parity_gametests, "verify_save") as save:
            folder = Path(root) / "0000"
            scenario = folder / case["name"]
            files = {
                folder.parent / "selection.json": {"probes": [row | {"group": "gametests"}]},
                folder.parent / "schedule.json": [slot],
                folder / "parity.json": parity,
                folder / "batch.json": {"candidate_image_id": image, "parity": parity,
                                        "differences": [{"kind": "world", "key": "file data/minecraft/weather.dat"}],
                                        "unassigned": [0], "missing_reads": [],
                                        "missing_reads_by_server": {"java-ref": [], "coagulate": []}},
                folder / "cases" / (case["name"] + ".json"): case,
                scenario / "scenario.json": case,
            }
            for lane in ("java-ref", "coagulate"):
                files[scenario / lane / "result.json"] = result | {"server": lane}
            for path, value in files.items():
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(value))
            self.assertEqual(check_batch(folder, "180", image), 6)
            self.assertEqual([call.args[0].name for call in save.call_args_list], ["java-ref", "coagulate"])
            for call, lane in zip(tickets.call_args_list, ("java-ref", "coagulate"), strict=True):
                self.assertEqual(call.args[0], scenario / lane / "world/dimensions/minecraft/overworld/data/minecraft/chunk_tickets.dat")
                self.assertTrue(call.kwargs["typed"])
            with patch("harness.suite.gametest_reads.scheduled_batch", return_value=[row]) as schedule:
                self.assertEqual(replay(folder, "180", image, "digest"), (6, "shared"))
                schedule.assert_called_once_with(folder, "digest", {"gametests/180"})
            for change in ({"DataVersion": Tag("long", 5141)}, {"data": Tag("list", [], "compound")},
                           {"data": Tag("compound", {"tickets": Tag("list", [Tag("compound", {})], "compound")})}):
                bad = Tag("compound", empty.value | change)
                for values in ([bad, empty], [empty, bad]):
                    tickets.side_effect = values
                    with self.assertRaisesRegex(ValueError, "chunk tickets"):
                        check_batch(folder, "180", image)
            tickets.side_effect = None
            for path, value in (
                (folder.parent / "selection.json", {"probes": []}),
                (folder.parent / "schedule.json", [slot, slot]),
                (folder.parent / "schedule.json", [slot | {"index": False}]),
                (scenario / "scenario.json", case | {"steps": []}),
                (scenario / "coagulate" / "result.json", result | {"server": "java-ref"}),
                (scenario / "java-ref" / "result.json", result | {"server": "java-ref", "steps": []}),
            ):
                with self.subTest(path=path), self.assertRaises(ValueError):
                    path.write_text(json.dumps(value))
                    check_batch(folder, "180", image)
                path.write_text(json.dumps(files[path]))
            passed = [row | {"status": "pass", "diffs": 0}]
            (folder / "parity.json").write_text(json.dumps(passed))
            (folder / "batch.json").write_text(json.dumps(files[folder / "batch.json"] | {
                "parity": passed, "differences": [], "unassigned": []}))
            self.assertEqual(replay(folder, "180", image, None), (6, "pass"))
            shifted = deepcopy(result)
            for record in shifted["steps"]:
                if record["phase"] == "steps" and record["input"] == "time query gametime":
                    record["output"] = f"The game time is {plan.game_time(record['output']) + 1} tick(s)"
            (scenario / "coagulate/result.json").write_text(json.dumps(shifted | {"server": "coagulate"}))
            with self.assertRaisesRegex(ValueError, "wrong GameTest clock"):
                check_batch(folder, "180", image)
            step = next(s for s in result["steps"] if s["input"] == row["details"]["observe"])
            step["output"] = step["output"].replace("x:4,y:65", "y:65,x:4")
            (scenario / "coagulate/result.json").write_text(json.dumps(result | {"server": "coagulate"}))
            with self.assertRaisesRegex(ValueError, "Stored GameTest pass"):
                check_batch(folder, "180", image)
