"""Check periodic reporting without starting the lab."""

from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest
from unittest.mock import patch

from harness.diff import parity_cycle as cycle


class CycleTest(unittest.TestCase):
    def test_only_current_verified_batches_count(self):
        def row(key, group):
            return {"group": group, "registry": "block", "id": key, "entry": key,
                    "variant": "debug", "class": "Block", "pos": [0, 0, 0], "details": {"ticks": [0]}}

        plan = [row("a", "blocks"), row("unrun", "portals")]
        image = "sha256:" + "a" * 64

        def run(probes, folder):
            folder.mkdir()
            lane = {("a", "live", 0): "stone"}
            return {"java-ref": lane, "coagulate": lane}, [], image

        root = Path(self.enterContext(TemporaryDirectory()))
        binary = root / "coagulate/bin/coagulate"
        binary.parent.mkdir(parents=True)
        binary.write_bytes(b"test")
        out = root / "cycle" / "results"
        out.parent.mkdir()
        self.enterContext(patch.dict(cycle.os.environ))
        self.enterContext(patch.object(cycle.parity_lab, "PROJECT", "test"))
        self.enterContext(patch.object(cycle.parity_lab.orchestrate, "HARNESS", str(root)))
        self.enterContext(patch.object(cycle.shutil, "disk_usage", return_value=type("Disk", (), {"free": 2**40})))
        self.enterContext(patch.object(cycle.parity_report, "all_probes", return_value=plan))
        self.enterContext(patch.object(cycle.parity_lab, "run", side_effect=run))
        with patch.object(cycle, "verify_binary", side_effect=ValueError("wrong binary")):
            with self.assertRaisesRegex(RuntimeError, "no candidate evidence"):
                cycle.run(out, "12345678", float("inf"))
        self.assertFalse((out / "latest.json").exists())
        out = out.with_name("retry")
        with patch.object(cycle, "verify_binary") as verify:
            cycle.run(out, "12345678", float("inf"))
            verify.assert_called_once()
        data = json.loads((out / "latest.json").read_text())
        self.assertEqual(data["commit"], "12345678")
        self.assertEqual([data[k] for k in ("sampled", "passed", "failed", "missing")], [2, 1, 1, 1])
        self.assertEqual(data["groups"]["portals"], {"population": 1, "sampled": 1, "passed": 0, "failed": 1, "missing": 1})
