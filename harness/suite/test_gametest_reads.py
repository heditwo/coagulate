import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from harness.diff import parity_gametests, test_parity_gametests
from .gametest_reads import check_batch


class ScheduledGameTest(unittest.TestCase):
    def test_rotation_requires_both_scheduled_lanes_and_saves(self):
        row, case, _, result = test_parity_gametests.GameTestProbeTest().lane(2)
        row["class"] = "FunctionGameTestInstance"
        image = "sha256:" + "a" * 64
        slot = {"queue": "gametests/180", "index": 0, "probes": [row["id"]]}
        parity = [row | {"status": "fail", "diffs": 6}]
        with tempfile.TemporaryDirectory() as root, \
                patch.object(parity_gametests, "manifest_probes", return_value=[row]), \
                patch.object(parity_gametests, "verify_save") as save:
            folder = Path(root) / "0000"
            scenario = folder / case["name"]
            files = {
                folder.parent / "selection.json": {"probes": [row | {"group": "gametests"}]},
                folder.parent / "schedule.json": [slot],
                folder / "parity.json": parity,
                folder / "batch.json": {"candidate_image_id": image, "parity": parity},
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
