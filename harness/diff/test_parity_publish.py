"""Publication controls for sampled parity results."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from harness.diff import parity_publish as publisher, parity_sample


class PublishTest(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory()))
        self.run = self.home / "run"
        self.run.mkdir()
        self.output = self.home / ".cache/coagulate/parity"
        self.enterContext(patch.object(Path, "home", return_value=self.home))
        self.plan = [{"group": "blocks", "id": f"block/{i}/debug", "class": "Block"} for i in range(8)]
        self.plan.append({"group": "items", "id": "item/stone/air", "class": "Item"})
        self.enterContext(patch.object(publisher.parity_report, "all_probes", return_value=self.plan))
        self.ledger = self.enterContext(patch.object(publisher.class_ledger, "resolve_classes", return_value={
            "Block": {"owner": "blocks"}, "Item": {"owner": "inventory"}}))
        self.commit = "abc12345"
        self.enterContext(patch.object(parity_sample, "SAMPLE_SIZE", 3))
        selected, populations = parity_sample.draw(self.plan, 3, 42)
        statuses = {selected[0]["id"]: "pass", selected[1]["id"]: "fail"}
        self.latest, self.sample = parity_sample.report(self.commit, 42, populations, selected, statuses)

    def publish(self):
        (self.run / "latest.json").write_text(json.dumps(self.latest))
        (self.run / "sample.json").write_text(json.dumps(self.sample))
        publisher.publish(self.run, self.commit)

    def test_publish_by_owner_and_replace_latest_last(self):
        order = []
        replace = Path.replace

        def record(source, target):
            order.append(target.name)
            return replace(source, target)

        with patch.object(Path, "replace", record):
            self.publish()
        self.assertEqual(order, ["failures.json", "sample.json", "latest.json"])
        self.ledger.assert_called_once_with(self.home / ".local/share/coagulate/ledger.sqlite", {"Block", "Item"})
        self.assertEqual(json.loads((self.output / "sample.json").read_text()), self.sample)
        self.assertEqual(json.loads((self.output / "failures.json").read_text()),
                         {"blocks": [self.sample[1]["id"]], "inventory": ["item/stone/air"]})
        latest = json.loads((self.output / "latest.json").read_text())
        self.assertEqual(latest, self.latest)
        self.assertEqual((latest["failed"], latest["missing"]), (2, 1))
        self.assertAlmostEqual(latest["estimate_pct"], 100 * 4 / 9)

    def test_bad_summary_preserves_previous_publication(self):
        self.publish()
        previous = {p: p.read_bytes() for p in self.output.iterdir()}
        for change in ({"commit": "deadbeef"}, {"method": "census"}, {"seed": True},
                       {"passed": True}, {"failed": 1}, {"missing": -1}, {"sampled": 4}, {"population": 8},
                       {"groups": {"blocks": self.latest["groups"]["blocks"]}},
                       {"estimate_pct": 100 / 3}, {"ci95_pct": 101}, {"ci95_pct": 0}):
            with self.subTest(change=change), patch.dict(self.latest, change), self.assertRaises(ValueError):
                self.publish()
        self.assertEqual({p: p.read_bytes() for p in self.output.iterdir()}, previous)

    def test_reject_smaller_draw_even_if_totals_match(self):
        with patch.object(parity_sample, "SAMPLE_SIZE", 4), self.assertRaisesRegex(ValueError, "roster"):
            self.publish()
        self.assertFalse(self.output.exists())

    def test_keep_newer_cycle(self):
        self.publish()
        previous = {p: p.read_bytes() for p in self.output.iterdir()}
        self.latest["at"] = "2000-01-01T00:00:00+00:00"
        with self.assertRaisesRegex(ValueError, "newer"):
            self.publish()
        self.assertEqual({p: p.read_bytes() for p in self.output.iterdir()}, previous)

    def test_sample_identity_and_status(self):
        unused = next(row["id"] for row in self.plan if row["id"] not in {s["id"] for s in self.sample})
        for change in ({"id": self.sample[1]["id"]}, {"id": unused}, {"id": "block/0"},
                       {"group": "items"}, {"class": "Item"}, {"status": "skip"}, {"status": "fail"}):
            with self.subTest(change=change), patch.dict(self.sample[0], change), self.assertRaises(ValueError):
                self.publish()
        self.ledger.assert_not_called()
        self.assertFalse(self.output.exists())

    def test_all_missing(self):
        selected, populations = parity_sample.draw(self.plan, 3, 42)
        self.latest, self.sample = parity_sample.report(self.commit, 42, populations, selected, {})
        with self.assertRaisesRegex(ValueError, "missing"):
            self.publish()
        self.assertFalse(self.output.exists())

    def test_unresolved_ledger(self):
        self.ledger.side_effect = ValueError("unknown class")
        with self.assertRaisesRegex(ValueError, "unknown class"):
            self.publish()
        self.assertFalse(self.output.exists())
