import io
import json
from pathlib import Path
import tempfile
import unittest

from harness.suite.seed_join import capture_steps, export_trace, join_plan, online
from harness.suite.seed_saddle import CALLERS, pig_draws, pig_source, saddle_plan


class SeedExport(unittest.TestCase):
    def setUp(self):
        self.rows = [
            "index\tunix_ms\tthread\tfactory\tsequence\tseed_hex\tcaller1\tcaller2\tcaller3\n",
            "1\t1000\tmain\tgenerateUniqueSeed\t1\t2fd89ddcd351e3dc\ta\tb\tc\n",
            "2\t1100\tworker\tcreateThreadLocalInstance.shared\t0\t123456789abcdef0\tx\ty\tz\n",
            "3\t1200\tmain\tcreateThreadLocalInstance.gameplay\t1\t9e3779b97f4a7c15\td\te\tf\n",
            "4\t1300\tmain\tgenerateUniqueSeed\t2\td72bcc3aedda868c\tg\th\ti\n",
        ]

    def test_seed_profiles_keep_the_same_join(self):
        for profile in ("default", "flat", "flat-online"):
            self.assertEqual(join_plan(profile), {"name": "seed-join", "profile": profile,
                             "capture_only": True, "prelude": [], "steps": [{"join": "Probe"}]})
            self.assertEqual(online(profile), profile != "flat")

    def test_capture_binds_the_reference_join_and_export_time(self):
        case = join_plan("flat")
        step = dict(step=0, phase="steps", kind="join", input="Probe", output={"spawned": True}, start=1, end=2)
        result = dict(scenario=case["name"], server="java-ref", bots={"Probe": {"errors": []}}, steps=[step])
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "result.json"
            path.write_text(json.dumps(result))
            self.assertEqual(capture_steps(case, path), [step])
            changes = ({"server": "coagulate"}, {"scenario": "other"}, {"errors": ["timeout"]},
                       {"bots": {"Probe": {"errors": [], "disconnect_reason": "lost"}}},
                       {"steps": [{k: v for k, v in step.items() if k != "end"}]},
                       *({"steps": [step | delta]} for delta in
                         ({"errors": ["timeout"]}, {"end": 0}, {"input": "Other"}, {"output": {"spawned": 1}})))
            for change in changes:
                with self.subTest(change=change), self.assertRaises(ValueError):
                    path.write_text(json.dumps(result | change))
                    capture_steps(case, path)

    def test_join_boundary(self):
        out = io.StringIO()
        self.assertEqual(export_trace(iter(self.rows), out, 1.2), 3)
        self.assertEqual(out.getvalue(), "".join(self.rows[:4]))

    def test_saddle_capture_uses_the_delayed_flat_case(self):
        case = saddle_plan()
        self.assertEqual(case["profile"], "flat")
        self.assertTrue(case["capture_only"])
        self.assertEqual(case["name"], "gameplay--saddle-pig-delayed")
        self.assertEqual([s["note"][0] for s in case["steps"] if "interact" in s], [2])

    def test_summon_requires_an_unambiguous_living_entity_constructor(self):
        summon = {"start": 1.0, "end": 1.5}
        row = "240\t1200\tServer thread\tgenerateUniqueSeed\t237\tfc30469a57cfa99c\t" + "\t".join(CALLERS) + "\n"
        self.assertEqual(pig_source([row], summon), (237, 0xfc30469a57cfa99c))
        for rows in ([], [row, row], [row.replace("1200", "999")], [row.replace("1200", "1501")],
                     [row.replace("LivingEntity", "Other")], [row.replace("generateUniqueSeed", "other")]):
            with self.assertRaises(ValueError):
                pig_source(rows, summon)

    def test_seed_saddle_20261228_matches_spawn_and_sound(self):
        pig, sound = pig_draws(0xfc30469a57cfa99c)
        self.assertEqual(str(pig), "02b8ce07-7d9e-4329-96f1-5fe3822a6e33")
        self.assertEqual(sound, -7375255301420671581)
        self.assertNotEqual(pig_draws(0xed788e62ca4ce4ac), (pig, sound))

    def test_bad_sequence(self):
        for index in (1, 3, 4):
            with self.subTest(index=index), self.assertRaises(ValueError):
                rows = self.rows.copy()
                fields = rows[index].split("\t")
                fields[5] = "0"
                rows[index] = "\t".join(fields)
                export_trace(iter(rows), io.StringIO(), 2)

    def test_invalid_trace_is_not_exported(self):
        for bad in ("", "1\n", self.rows[2].rstrip(), self.rows[2].replace("shared", "unknown"),
                    self.rows[2].replace("\t0\t", "\t1\t"), self.rows[2].replace("123456789abcdef0", "redacted"),
                    self.rows[2].replace("123456789abcdef0", "1234"),
                    self.rows[2].replace("\ty\t", "\tnet.minecraft.util.crypto.Test.sign\t")):
            rows = self.rows.copy()
            rows[2] = bad
            out = io.StringIO()
            with self.assertRaises(ValueError):
                export_trace(iter(rows), out, 2)
            self.assertEqual(out.getvalue(), "".join(rows[:2]))
        for rows in ([], self.rows[1:]):
            with self.assertRaisesRegex(ValueError, "header"):
                export_trace(iter(rows), io.StringIO(), 2)

    def test_missing_call(self):
        del self.rows[2]
        with self.assertRaises(ValueError):
            export_trace(iter(self.rows), io.StringIO(), 2)

    def test_zero_records_before_join(self):
        for rows in (self.rows[:1], self.rows):
            with self.assertRaisesRegex(ValueError, "Missing seed sequence"):
                export_trace(iter(rows), io.StringIO(), 0.5)
