import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from harness.diff.barrier_times import summarize
from harness.diff.test_comparison_evidence import result


class BarrierTimesTest(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory())) / "demo"
        for lane in ("java-ref", "coagulate"):
            (self.folder / lane).mkdir(parents=True)
            self.write(lane)

    def write(self, lane, *, actions=(("join", "A"), ("join", "B")), bots=("A", "B"), **changes):
        data = result(lane)
        data["bots"] = {name: {"errors": []} for name in bots}
        step = data["steps"].pop()
        for index, (kind, name) in enumerate(actions):
            data["steps"].append(dict(step, step=index, kind=kind, input=name, start=1, end=1, timing_ns={}))
        step.update(step=len(actions), timing_ns={"sync": {"A": 100, "B": 80}, "tellraw": {"B": 10, "A": 90}})
        step.update(changes)
        data["steps"].append(step)
        (self.folder / lane / "result.json").write_text(json.dumps(data))

    def test_timed_players_need_bot_records_in_both_runs(self):
        for missing in ({"java-ref"}, {"coagulate"}, {"java-ref", "coagulate"}):
            for lane in ("java-ref", "coagulate"):
                self.write(lane, bots=("A",) if lane in missing else ("A", "B"))
            with self.subTest(missing=missing), self.assertRaisesRegex(ValueError, "Missing bot record for B"):
                summarize([self.folder])

    def test_matching_names_must_be_connected_at_the_timed_step(self):
        for actions in ((), (("join", "B"),), (("join", "A"), ("leave", "A"))):
            for lane in ("java-ref", "coagulate"):
                self.write(lane, actions=actions, timing_ns={"sync": {"A": 12}, "tellraw": {"A": 3}})
            with self.subTest(actions=actions), self.assertRaisesRegex(ValueError, "inactive player"):
                summarize([self.folder])
        for lane in ("java-ref", "coagulate"):
            self.write(lane, actions=(("join", "A"), ("leave", "A")), kind="join", input="A",
                       timing_ns={"sync": {"A": 12}, "tellraw": {"A": 3}})
        self.assertEqual(summarize([self.folder])["pairs"], 1)

    def test_subtract_before_aggregating_by_player(self):
        report = summarize([self.folder])
        self.assertEqual(report["pairs"], 2)
        self.assertEqual(report["java-ref"]["remainder"], {"median_ns": 40, "p95_ns": 70})
        self.assertEqual(report["coagulate"]["sync"], {"median_ns": 90, "p95_ns": 100})
        with self.assertRaisesRegex(ValueError, "Repeated"):
            summarize([self.folder, self.folder])

    def test_distinct_servers_and_empty_batches(self):
        self.write("coagulate", timing_ns={"sync": {"B": 20, "A": 10}, "tellraw": {"A": 5, "B": 4}})
        report = summarize([self.folder])
        self.assertEqual(report["coagulate"]["remainder"], {"median_ns": 10.5, "p95_ns": 16})
        self.assertEqual(report["java-ref"]["remainder"]["p95_ns"], 70)
        for lane in ("java-ref", "coagulate"):
            self.write(lane, timing_ns={})
        with self.assertRaisesRegex(ValueError, "No paired"):
            summarize([self.folder])

    def test_unpaired_or_invalid_timings_fail(self):
        for change in ({"input": "other"}, {"error": "timeout"}, {"timing_ns": {}},
                       {"timing_ns": {"sync": {"A": 12}}},
                       {"timing_ns": {"sync": {"A": 12}, "tellraw": {"A": 13}}},
                       {"timing_ns": {"sync": {"A": 12}, "tellraw": {"A": False}}}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.write("coagulate", **change)
                summarize([self.folder])
