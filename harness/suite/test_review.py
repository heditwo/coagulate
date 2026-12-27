import json
from pathlib import Path
import tempfile
import unittest

from harness.diff.test_rules import number, sound
from harness.suite.results import verify
from harness.suite.scenario import authored, compile_case
from harness.suite.sound import pitches


class ReviewCases(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        cases = {name: compile_case(area, name, case)
                 for area, name, case in authored("nightly") if area == "review"}
        self.case = cases["fixed-pitch"]
        self.case["prelude"] = []
        self.rows = []
        self.starts = {}
        for i, step in enumerate(self.case["steps"]):
            tick, field = step["note"]
            kind, = step.keys() - {"note", "settle"}
            self.starts[tick, field] = i
            output = f"The game time is {tick + 23} tick(s)" if field == "clock" else "ok"
            if kind == "join":
                output = {"spawned": True}
            self.rows.append(dict(step=i, start=i, phase="steps", kind=kind, input=step[kind], output=output,
                                  end_game_time=f"The game time is {tick + 23} tick(s)"))

    def lane(self, name, pitches, event="minecraft:entity.experience_orb.pickup", seed=123, server=None):
        directory = self.root / name
        (directory / "traces").mkdir(parents=True, exist_ok=True)
        result = dict(scenario=self.case["name"], server=server or name, bots={"Probe": {"errors": []}}, steps=self.rows)
        (directory / "result.json").write_text(json.dumps(result))
        frames = [sound(100, 1.5, name=event) | {"t": self.starts[0, "setup"] + 0.2}]
        for tick, pitch in enumerate(pitches, 1):
            frames.append(sound(seed, pitch, name=event) | {"t": self.starts[tick, "action"] + 0.1})
        for frame in frames:
            frame["hex"] = "78" + frame["hex"][2:]
        records = number(frames)
        records[0]["started"] = "1970-01-01T00:00:00+00:00"
        records.append({"type": "end", "frames": len(frames), "errors": []})
        (directory / "traces/Probe.jsonl").write_text("".join(json.dumps(r) + "\n" for r in records))

    def compare(self):
        return verify(self.root, self.case, [], 0, False)

    def test_identical_invalid_end_times(self):
        self.lane("java-ref", [1.0, 0.5])
        self.lane("coagulate", [1.0, 0.5])
        self.assertEqual(verify(self.root, self.case, [], 0, False, evidence_version=4)["status"], "pass")
        for index, count in [(self.starts[0, "clock"], 0), (self.starts[1, "clock"], 3),
                             (self.starts[1, "clock"] + 1, 3)]:
            row = self.rows[index]
            original = row.pop("end_game_time")
            for value in (None, "The game time is 99 tick(s)", "invalid"):
                if value:
                    row["end_game_time"] = value
                for lane in ("java-ref", "coagulate"):
                    self.lane(lane, [1.0, 0.5])
                result = verify(self.root, self.case, [], 0, False, evidence_version=4)
                self.assertTrue(result["field"].endswith(".end_game_time"), result)
                self.assertEqual(result["observations_compared"], count)
            row["end_game_time"] = original

    def test_raw_sound_evidence(self):
        self.lane("java-ref", [1.0, 0.5], seed=-456)
        lane = self.root / "java-ref"
        seeds = {}
        pitches(lane, self.rows, seeds=seeds)
        self.assertEqual(seeds, {self.starts[tick, "action"]: [-456] for tick in (1, 2)})
        path = lane / "traces/Probe.jsonl"
        rows = list(map(json.loads, path.read_text().splitlines()))
        raw = rows[2]["hex"]
        for invalid in ["00" + raw[2:], raw + "00"] + [raw[:i] for i in range(0, len(raw), 2)]:
            rows[2]["hex"] = invalid
            path.write_text("".join(json.dumps(row) + "\n" for row in rows))
            with self.assertRaises(ValueError):
                pitches(lane, self.rows)

    def test_different_seed_at_same_pitch(self):
        self.lane("java-ref", [1.0, 0.5], seed=123)
        self.lane("coagulate", [1.0, 0.5], seed=-456)
        result = self.compare()
        self.assertEqual((result["status"], result["tick"]), ("fail", 1))
        self.assertTrue(result["field"].endswith(".sound.seed"))
        index = self.starts[1, "action"]
        self.assertEqual(result["sound_seeds"]["coagulate"][index], [-456])
        self.assertEqual(verify(self.root, self.case, [], 0, False, verify_agent=True)["status"], "fail")
        self.lane("coagulate", [1.0, 0.5], seed=-456, server="java-ref")
        self.assertEqual(verify(self.root, self.case, [], 0, True, verify_agent=True)["status"], "pass")
        self.assertEqual(verify(self.root, self.case, [], 0, True)["status"], "fail")
        self.lane("coagulate", [1.0, 0.8], seed=-456, server="java-ref")
        self.assertTrue(verify(self.root, self.case, [], 0, True, verify_agent=True)["field"].endswith(".sound.pitch"))

    def test_pitch_at_same_seed(self):
        self.lane("java-ref", [1.0, 0.5])
        self.lane("coagulate", [1.0, 0.5])
        self.assertEqual(self.compare()["status"], "pass")
        self.lane("coagulate", [1.0, 0.8])
        result = self.compare()
        self.assertEqual((result["status"], result["tick"]), ("fail", 2))
        self.assertTrue(result["field"].endswith(".sound.pitch"))
        index = self.starts[2, "action"]
        self.assertEqual(result["sound_pitches"]["java-ref"][index], [0.5])
        self.assertNotEqual(result["sound_pitches"]["coagulate"][index], [0.5])

    def test_missing_sound_in_both_lanes(self):
        self.lane("java-ref", [1.0])
        self.lane("coagulate", [1.0])
        result = self.compare()
        self.assertEqual((result["status"], result["tick"]), ("fail", 2))
        self.assertTrue(result["field"].endswith(".sound.missing"))

    def test_pre_rename_sound_capture(self):
        self.lane("java-ref", [1.0, 0.5])
        self.lane("coagula", [1.0, 0.5])
        result = self.compare()
        self.assertEqual((result["status"], result["observations_equal"]), ("pass", 4))
        self.assertEqual(result["sound_pitches"]["coagula"], result["sound_pitches"]["java-ref"])

    def test_playsound_overrides_random_pitch_rule(self):
        event = "minecraft:entity.item.pickup"
        for tick in (1, 2):
            index = self.starts[tick, "action"]
            command = self.rows[index]["input"].replace("minecraft:entity.experience_orb.pickup", event)
            self.rows[index]["input"] = self.case["steps"][index]["rcon"] = command
        self.lane("java-ref", [1.0, 0.5], event)
        self.lane("coagulate", [1.0, 0.8], event)
        result = self.compare()
        self.assertEqual((result["status"], result["tick"]), ("fail", 2))
        self.assertTrue(result["field"].endswith(".sound.pitch"))
