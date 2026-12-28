"""Check periodic reporting without starting the lab."""

from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest
from unittest.mock import patch

from harness.diff import parity_cycle as cycle


class CycleTest(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        binary = root / "coagulate/bin/coagulate"
        binary.parent.mkdir(parents=True)
        binary.write_bytes(b"test")
        self.enterContext(patch.dict(cycle.os.environ))
        self.enterContext(patch.object(cycle.parity_lab, "PROJECT", "test"))
        self.enterContext(patch.object(cycle.parity_lab.orchestrate, "HARNESS", str(root)))
        self.enterContext(patch.object(cycle.shutil, "disk_usage", return_value=type("Disk", (), {"free": 2**40})))
        self.root = root

    def test_unsafe_trace_root_stops_before_sampling(self):
        out = self.root / ".cache/coagulate/parity/cycles/run/results"
        with patch.object(Path, "home", return_value=self.root), patch.object(cycle.parity_report, "all_probes") as draw:
            with self.assertRaisesRegex(ValueError, "cache sync"):
                cycle.run(out, "12345678", float("inf"))
            draw.assert_not_called()
        self.assertFalse(out.exists())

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

        out = self.root / "results"
        self.enterContext(patch.object(cycle.parity_report, "all_probes", return_value=plan))
        self.enterContext(patch.object(cycle.parity_lab, "run", side_effect=run))
        with patch.object(cycle, "verify_binary", side_effect=ValueError("wrong binary")):
            with self.assertRaisesRegex(RuntimeError, "no candidate evidence"):
                cycle.run(out, "12345678", float("inf"))
        self.assertFalse((out / "latest.json").exists())
        self.assertEqual(set(json.loads((out / "unsupported.json").read_text())), {"unrun"})
        with (patch.object(cycle, "verify_binary"),
              patch.object(cycle.parity_lab, "run", side_effect=lambda probes, folder: (folder.mkdir() or {}, [], image)),
              self.assertRaisesRegex(RuntimeError, "no candidate evidence")):
            cycle.run(out.with_name("missing"), "12345678", float("inf"))
        out = out.with_name("retry")
        with (patch.object(cycle, "verify_binary") as verify,
              patch.object(cycle.parity_report, "outcomes", wraps=cycle.parity_report.outcomes) as outcomes):
            cycle.run(out, "12345678", float("inf"))
            verify.assert_called_once()
            outcomes.assert_called_once()
        data = json.loads((out / "latest.json").read_text())
        self.assertEqual(data["sample_sha256"], cycle.parity_sample.sample_digest(
            json.loads((out / "sample.json").read_text())))
        self.assertEqual(data["commit"], "12345678")
        self.assertEqual(data["candidate_sha256"], cycle.hashlib.sha256(b"test").hexdigest())
        self.assertEqual((data["unsupported"], data["verified_rows"], data["stop_reason"]), (1, 1, "queues_exhausted"))
        self.assertEqual(data["missing_by_reason"],
                         dict(unsupported=1, batch_error=0, unstarted=0, incomplete_evidence=0))
        self.assertEqual([data[k] for k in ("sampled", "passed", "failed", "missing")], [2, 1, 1, 1])
        self.assertEqual(data["groups"]["portals"], {"population": 1, "sampled": 1, "passed": 0, "failed": 1, "missing": 1})

    def test_deadline_separates_unstarted_from_incomplete_evidence(self):
        rows = [{"group": "items", "registry": "item", "id": key, "entry": key,
                 "variant": "air", "class": "Item", "pos": [0, 0, 0], "details": {"ticks": [0]}}
                for key in ("a", "b", "c")]
        out = self.root / "results"

        def run(probes, folder):
            folder.mkdir()
            lane = {(probes[0]["id"], "live", 0): "stone"}
            lanes = {"java-ref": lane, "coagulate": lane} if folder.name == "0000" else {}
            return lanes, [], "sha256:" + "a" * 64

        with (patch.object(cycle.parity_report, "all_probes", return_value=rows),
              patch.object(cycle.parity_lab, "run", side_effect=run),
              patch.object(cycle, "verify_binary"),
              patch.object(cycle.time, "time", side_effect=[1, 2, 3])):
            cycle.run(out, "12345678", 3)
        data = json.loads((out / "latest.json").read_text())
        self.assertEqual(data["stop_reason"], "deadline")
        self.assertEqual(data["missing_by_reason"],
                         dict(unsupported=0, batch_error=0, unstarted=1, incomplete_evidence=1))

    def test_bad_batch_does_not_erase_independent_evidence(self):
        rows = [{"group": "items", "registry": "item", "id": key, "entry": key,
                 "variant": "air", "class": "Item", "pos": [0, 0, 0], "details": {"ticks": [0]}}
                for key in ("first", "timeout", "invalid", "malformed", "short", "last")]
        self.enterContext(patch.object(cycle.parity_report, "all_probes", return_value=rows))

        def run(probes, folder):
            folder.mkdir()
            key = probes[0]["id"]
            if key == "timeout":
                raise cycle.subprocess.TimeoutExpired("verify", 60)
            if key == "invalid":
                raise ValueError("invalid lane")
            if key == "malformed":
                raise TypeError("invalid comparison record")
            if key == "short":
                raise StopIteration
            lane = {(key, "live", 0): "stone"}
            return {"java-ref": lane, "coagulate": lane}, [], "sha256:" + "a" * 64

        out = self.root / "results"
        with patch.object(cycle.parity_lab, "run", side_effect=run), patch.object(cycle, "verify_binary"):
            cycle.run(out, "12345678", float("inf"))
        sample = json.loads((out / "sample.json").read_text())
        self.assertEqual({row["id"]: row["status"] for row in sample},
                         {"first": "pass", "timeout": "missing", "invalid": "missing", "malformed": "missing",
                          "short": "missing", "last": "pass"})
        errors = [json.loads(p.read_text()) for p in out.glob("*-error.json")]
        self.assertEqual(json.loads((out / "latest.json").read_text())["missing_by_reason"],
                         dict(unsupported=0, batch_error=4, unstarted=0, incomplete_evidence=0))
        self.assertEqual({error["probes"][0]: error["type"] for error in errors},
                         {"timeout": "TimeoutExpired", "invalid": "ValueError", "malformed": "TypeError",
                          "short": "StopIteration"})
        self.assertTrue(all(error["type"] in error["traceback"] for error in errors))
