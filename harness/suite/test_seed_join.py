import io
import unittest

from harness.suite.seed_join import export_trace, join_plan, online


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

    def test_join_boundary(self):
        out = io.StringIO()
        self.assertEqual(export_trace(iter(self.rows), out, 1.2), 3)
        self.assertEqual(out.getvalue(), "".join(self.rows[:4]))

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
