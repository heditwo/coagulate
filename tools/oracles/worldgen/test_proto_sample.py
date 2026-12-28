"""Unit tests for proto_sample.py: the text of saved proto chunks and the JFR step lines."""
import json
import os
import tempfile
import unittest

import proto_sample as ps
import region_nbt as n


def chunk(cx, cz, status, maps, post):
    return n.Tag(n.COMPOUND, [
        ("xPos", n.Tag(n.INT, cx)),
        ("zPos", n.Tag(n.INT, cz)),
        ("status", n.Tag(n.STRING, status)),
        ("Heightmaps", n.Tag(n.COMPOUND, [(k, n.Tag(n.LONG_ARRAY, v)) for k, v in maps])),
        ("PostProcessing", n.Tag(n.LIST, n.ListValue(n.LIST, [
            n.Tag(n.LIST, n.ListValue(n.SHORT if s else n.END, [n.Tag(n.SHORT, v) for v in s])) for s in post]))),
    ])


class SampleTextTests(unittest.TestCase):
    def test_proto_chunks_give_their_keys_and_full_chunks_only_a_status(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "r.0.-1.mca")
            with open(path, "wb") as f:
                f.write(bytes(8192))
            n.write_chunk(path, 1, -32, "", chunk(1, -32, "minecraft:terrain", [("OCEAN_FLOOR", [5, -6])], [[], [544, 800]]))
            n.write_chunk(path, 2, -32, "", chunk(2, -32, "minecraft:full", [("OCEAN_FLOOR", [1])], [[7]]))
            n.write_chunk(path, 3, -32, "", chunk(3, -32, "minecraft:structure_starts", [], [[]]))
            self.assertEqual(ps.sample_text(d, 12345), [
                "meta proto-sample 12345 -64 384",
                "status 1 -32 minecraft:terrain",
                "chunk 1 -32 minecraft:terrain 2",
                "heightmap OCEAN_FLOOR 5 -6",
                "post 1 544 800",
                "status 2 -32 minecraft:full",
                "status 3 -32 minecraft:structure_starts",
            ])


class StepLineTests(unittest.TestCase):
    def test_events_are_sorted_by_start_time_with_nanoseconds(self):
        def event(start, duration, x, z, status):
            return {"values": {"startTime": start, "duration": duration, "chunkPosX": x, "chunkPosZ": z,
                               "status": status, "eventThread": {"javaName": "Worker-Main-1"}}}
        events = json.dumps({"recording": {"events": [
            event("2026-12-27T16:03:17.575358734-05:00", "PT0.05271797S", 5, -3, "minecraft:features"),
            event("2026-12-27T16:03:17.459528577-05:00", "PT0.112447366S", 7, -2, "minecraft:features"),
        ]}})
        lines = ps.step_lines(events)
        self.assertEqual([l.split()[2:] for l in lines], [["7", "-2", "minecraft:features", "Worker-Main-1"],
                                                          ["5", "-3", "minecraft:features", "Worker-Main-1"]])
        self.assertEqual(lines[0].split()[1], "112447366")
        self.assertEqual(int(lines[1].split()[0]) - int(lines[0].split()[0]), 115830157)


class ArgumentTests(unittest.TestCase):
    def test_a_bad_seed_is_refused_before_any_work(self):
        with self.assertRaises(ValueError):
            ps.main(["capture", "12x", "/nonexistent"])
        with self.assertRaises(SystemExit):
            ps.main(["capture", "1", "/nonexistent", "--other"])


if __name__ == "__main__":
    unittest.main()