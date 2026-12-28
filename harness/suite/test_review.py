import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from harness.diff.test_rules import number, sound
from harness.diff.plan import BARRIER_PING
from harness.suite.results import EVIDENCE_VERSION, verify
from harness.suite.scenario import CONTROL_REPLIES, authored, compile_case
from harness.suite.sound import command_pitch, pitches
from harness.suite.trace import barrier_failure, client_barrier_failure


def chat_marker(index, driver="harness", *, template="{}", overlay=False):
    text = template.format(f"{driver}-barrier-{BARRIER_PING + index}").encode()
    raw = b"\x7d\x08" + len(text).to_bytes(2, "big") + text + bytes([overlay])
    return dict(type="frame", state="play", dir="s2c", name="system_chat", t=index + 0.8,
                hex=raw.hex(), len=len(raw))


class ReviewCases(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("harness.suite.results.block_states", return_value={"minecraft:stone"}))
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
            output = f"The game time is {tick + 23} tick(s)" if field == "clock" else CONTROL_REPLIES.get(field, "ok")
            if kind == "join":
                output = {"spawned": True}
            if kind == "client_block":
                output = "minecraft:stone"
            self.rows.append(dict(step=i, start=i, phase="steps", kind=kind, input=step[kind], output=output,
                                  end_game_time=f"The game time is {tick + 23 - (field == 'action')} tick(s)"))

    def lane(self, name, pitches, event="minecraft:entity.experience_orb.pickup", seed=123, server=None,
             chat=EVIDENCE_VERSION >= 10):
        directory = self.root / name
        (directory / "traces").mkdir(parents=True, exist_ok=True)
        result = dict(scenario=self.case["name"], server=server or name, bots={"Probe": {"errors": []}}, steps=self.rows)
        (directory / "result.json").write_text(json.dumps(result))
        frames = [sound(100, 1.5, name=event) | {"t": self.starts[0, "setup"] + 0.2}]
        for tick, pitch in enumerate(pitches, 1):
            frames.append(sound(seed, pitch, name=event) | {"t": self.starts[tick, "action"] + 0.1})
        for frame in frames:
            frame["hex"] = "78" + frame["hex"][2:]
            frame["len"] = len(frame["hex"]) // 2
        joined = next(row["step"] for row in self.rows if row["kind"] == "join")
        for index in range(joined, len(self.rows)):
            if chat:
                frames.append(chat_marker(index))
                continue
            for direction, name, prefix in (("c2s", "ping_request", "26"), ("s2c", "pong_response", "40")):
                frames.append(dict(type="frame", state="play", dir=direction, name=name, t=index + 0.8,
                                   hex=prefix + f"{BARRIER_PING + index:016x}", len=9))
        frames.sort(key=lambda frame: frame["t"])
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
            for value in (None, "The game time is 99 tick(s)", "invalid", original.replace("is ", "is 0"),
                          original.translate(str.maketrans("0123456789", "０１２３４５６７８９"))):
                if value:
                    row["end_game_time"] = value
                for lane in ("java-ref", "coagulate"):
                    self.lane(lane, [1.0, 0.5])
                result = verify(self.root, self.case, [], 0, False, evidence_version=4)
                self.assertTrue(result["field"].endswith(".end_game_time"), result)
                self.assertEqual(result["observations_compared"], count)
            row["end_game_time"] = original

    def test_identical_mistimed_inputs(self):
        for tick, field in [(0, "setup"), (1, "action"), (2, "advance")]:
            row = self.rows[self.starts[tick, field]]
            original = row["end_game_time"]
            row["end_game_time"] = "The game time is 99 tick(s)"
            for lane in ("java-ref", "coagulate"):
                self.lane(lane, [1.0, 0.5])
            result = self.compare()
            self.assertTrue(result["field"].endswith(".end_game_time"), result)
            self.assertEqual(result["observations_compared"], tick)
            row["end_game_time"] = original

    def test_failed_spawn_excludes_later_readings(self):
        next(row for row in self.rows if row["kind"] == "join")["output"] = {"spawned": False}
        for lane in ("java-ref", "coagulate"):
            self.lane(lane, [1.0, 0.5])
        result = self.compare()
        self.assertTrue(result["field"].endswith(".spawn"))
        self.assertEqual(result["observations_compared"], 0)

    def test_barrier_order_and_explicit_ping(self):
        steps = [{"join": "Probe"}, {"ping_request": ["Probe", -1]}, {"leave": "Probe"}, {"rcon": "list"}]
        path = self.root / "trace.jsonl"
        ping = {"state": "play", "dir": "c2s", "name": "ping_request", "hex": "26000000007a100000"}
        pong = {"state": "play", "dir": "s2c", "name": "pong_response", "hex": "40000000007a100000"}
        frames = [ping, pong, ping | {"hex": "26ffffffffffffffff"}, pong | {"hex": "40ffffffffffffffff"},
                  ping | {"hex": "26000000007a100001"}, pong | {"hex": "40000000007a100001"}]

        def check(indices):
            path.write_text("".join(json.dumps(frames[i]) + "\n" for i in indices))
            return barrier_failure(path, steps, "Probe", 0)

        self.assertIsNone(check(range(6)))
        self.assertIsNone(check([0, 1, 2, 4, 3, 5]))
        self.assertEqual(check([1, 0, 2, 3, 4, 5]), 0)
        self.assertEqual(check([0, 2, 1, 3, 4, 5]), 0)
        self.assertEqual(check([0, 1, 2, 3, 4, 5, 5]), 1)
        self.assertEqual(check(range(5)), 1)

    def test_chat_barriers_require_exact_order_and_driver(self):
        for lane in ("java-ref", "coagulate"):
            self.lane(lane, [1.0, 0.5], chat=True)

        def replay():
            return verify(self.root, self.case, [], 0, False, evidence_version=10)

        self.assertEqual(replay()["status"], "pass")
        path = self.root / "coagulate/traces/Probe.jsonl"
        original = path.read_text()
        step = self.starts[2, "action"]
        text = f"harness-barrier-{BARRIER_PING + step}".encode()
        for replacement in (text[:-1] + b"x", text.replace(b"harness", b"invalid"),
                            f"harness-barrier-{BARRIER_PING + step - 1}".encode()):
            path.write_text(original.replace(text.hex(), replacement.hex()))
            result = replay()
            self.assertEqual((result["status"], result["step"], result["observations_compared"]), ("fail", step, 2))
        self.lane("coagulate", [1.0, 0.5], chat=False)
        self.assertEqual(replay()["observations_compared"], 0)

    def test_chat_marker_content_and_sequence(self):
        steps = [{"join": "Probe"}, {"rcon": "list"}, {"leave": "Probe"}]
        path = self.root / "trace.jsonl"
        for driver in ("harness", "suite"):
            first, second = (chat_marker(i, driver) for i in range(2))
            digits = str(BARRIER_PING)
            full_width = digits.translate(str.maketrans("0123456789", "０１２３４５６７８９"))
            cases = {
                "complete": ([first, second], None),
                "leading zero": ([chat_marker(0, driver, template=f"{driver}-barrier-0{digits}"), second], 0),
                "full-width digits": ([chat_marker(0, driver, template=f"{driver}-barrier-{full_width}"), second], 0),
                "wrapped": ([chat_marker(0, driver, template="chat about {} later"), second], 0),
                "overlay": ([chat_marker(0, driver, overlay=True), second], 0),
                "previous": ([chat_marker(-1, driver), first, second], 0),
                "reversed": ([second, first], 0),
                "duplicate": ([first, first, second], 1),
                "after leave": ([first, second, second], 1),
                "missing": ([first], 1),
                "wrong driver": ([chat_marker(0, "suite" if driver == "harness" else "harness"), second], 0),
            }
            for case, (frames, failure) in cases.items():
                with self.subTest(driver=driver, case=case):
                    path.write_text("".join(json.dumps(frame) + "\n" for frame in frames))
                    if driver == "harness":
                        actual = barrier_failure(path, steps, "Probe", 0, chat=True)
                    else:
                        actual = client_barrier_failure(path, steps, "Probe", 0)
                    self.assertEqual(actual, failure)

    def test_explicit_ping_still_needs_a_pong_with_chat_markers(self):
        steps = [{"join": "Probe"}, {"ping_request": ["Probe", -1]}, {"leave": "Probe"}]
        path = self.root / "trace.jsonl"
        ping = {"state": "play", "dir": "c2s", "name": "ping_request", "hex": "26ffffffffffffffff"}
        pong = {"state": "play", "dir": "s2c", "name": "pong_response", "hex": "40ffffffffffffffff"}
        for exchange, failure in (([ping, pong], None), ([ping], 1), ([pong, ping], 1), ([], 1)):
            frames = [chat_marker(0), *exchange, chat_marker(1)]
            path.write_text("".join(json.dumps(frame) + "\n" for frame in frames))
            self.assertEqual(barrier_failure(path, steps, "Probe", 0, chat=True), failure)

    def test_same_bad_pong_in_both_lanes(self):
        step = self.starts[2, "action"]
        for lane in ("java-ref", "coagulate"):
            self.lane(lane, [1.0, 0.5], chat=False)
            path = self.root / lane / "traces/Probe.jsonl"
            raw = "40" + f"{BARRIER_PING + step:016x}"
            path.write_text(path.read_text().replace(raw, "400000000000000000"))
        result = verify(self.root, self.case, [], 0, False, evidence_version=9)
        self.assertEqual((result["status"], result["step"], result["observations_compared"]), ("fail", step, 2))
        self.assertTrue(result["field"].endswith(".barrier"))

    def test_raw_sound_evidence(self):
        self.lane("java-ref", [1.0, 0.5], seed=-456)
        lane = self.root / "java-ref"
        seeds = {}
        pitches(lane, self.rows, seeds=seeds)
        self.assertEqual(seeds, {self.starts[tick, "action"]: [-456] for tick in (1, 2)})
        path = lane / "traces/Probe.jsonl"
        rows = list(map(json.loads, path.read_text().splitlines()))
        target = next(row for row in rows if row.get("name") == "sound" and row["t"] > self.starts[1, "action"])
        raw = target["hex"]
        for invalid in ["00" + raw[2:], raw + "00"] + [raw[:i] for i in range(0, len(raw), 2)]:
            target["hex"] = invalid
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

    def test_matching_wrong_command_pitch_fails(self):
        for lane in ("java-ref", "coagulate"):
            self.lane(lane, [1.0, 1.0])
        result = self.compare()
        self.assertEqual((result["status"], result["tick"]), ("fail", 2))
        self.assertTrue(result["field"].endswith(".sound.pitch"))
        prefix = "execute at Probe run playsound example master Probe"
        self.assertEqual(command_pitch(prefix), 1.0)
        self.assertEqual(command_pitch(prefix + " ~ ~ ~ 2 0.8 0.1"), 0.800000011920929)
        for bad in ("2.1", "-1", "nan"):
            with self.assertRaises(ValueError):
                command_pitch(prefix + " ~ ~ ~ 1 " + bad)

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
