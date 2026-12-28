import itertools
import unittest
from unittest.mock import patch

from .block_pads import CAPACITY, compact_batch
from .test_update_reads import sample
from .update_reads import check_update_lane


def targets(size):
    rows, _ = sample("random_tick")
    return [rows[0] | {"id": f"block/{i}/random_tick", "registry": "block", "pos": [8, 65, 8 + 16 * i]}
            for i in range(size)]


def compact_lane(rows):
    _, result = sample("random_tick")
    steps = []

    def add(record, **changes):
        steps.append(record | changes | {"step": len(steps)})

    for record in result["steps"]:
        if record["kind"] == "client_block":
            for row in rows:
                add(record, input=["Probe", *row["pos"]])
        elif record["input"] == "forceload add 8 8":
            for row in rows:
                x, _, z = row["pos"]
                add(record, input=f"forceload add {x} {z}",
                    output=f"Marked chunk [{x // 16}, {z // 16}] in minecraft:overworld to be force loaded")
        elif record["input"] == "setblock 8 64 8 minecraft:stone":
            for row in rows:
                x, _, z = row["pos"]
                for y, spec in ((64, "stone"), (65, "sand strict")):
                    add(record, input=f"setblock {x} {y} {z} minecraft:{spec}", output=f"Changed the block at {x}, {y}, {z}")
                add(record, input=f"execute if block {x} 65 {z} minecraft:sand", output="Test passed")
        elif record["input"] not in ("setblock 8 65 8 minecraft:sand strict", "execute if block 8 65 8 minecraft:sand"):
            add(record)
    return result | {"steps": steps}


class BlockPads(unittest.TestCase):
    def test_one_view_keeps_each_probe_and_leaves_a_chunk_between_targets(self):
        rows = targets(CAPACITY)
        placed = compact_batch(rows)
        self.assertEqual(rows, targets(CAPACITY))
        self.assertEqual(placed, compact_batch(placed))
        self.assertEqual(placed[0]["pos"], [8, 65, 8])
        for row, pad in zip(rows, placed, strict=True):
            self.assertEqual(pad | {"pos": row["pos"]}, row)
            x, y, z = pad["pos"]
            self.assertEqual((x % 16, y, z % 16), (8, 65, 8))
            self.assertLessEqual(max(abs(x - 8), abs(z - 8)), 64)
        for first, second in itertools.combinations(placed, 2):
            self.assertGreaterEqual(max(abs(a - b) for a, b in zip(first["pos"], second["pos"])), 32)
        for bad in ([], targets(CAPACITY + 1), rows[:1] * 2, [rows[0] | {"variant": "debug"}],
                    [rows[0], rows[1] | {"variant": "water"}], [rows[0] | {"registry": "item"}]):
            with self.assertRaises(ValueError):
                compact_batch(bad)

    @patch("harness.suite.update_reads.block_states", return_value={"minecraft:sand", "minecraft:air"})
    @patch("harness.suite.update_reads.verify_client_blocks")
    def test_random_tick_requires_all_four_reads_per_pad_and_one_rule_change(self, verify, states):
        rows = compact_batch(targets(CAPACITY))
        result = compact_lane(rows)
        steps = result["steps"]
        check_update_lane(rows, "java-ref", result, "trace", compact=True)
        verify.assert_called_once_with("trace", "java-ref", steps, "Probe", 7 + CAPACITY)
        with self.assertRaises(ValueError):
            check_update_lane(rows, "java-ref", result, "trace")
        with self.assertRaises(ValueError):
            check_update_lane(rows[::-1], "java-ref", result, "trace", compact=True)
        for record in steps:
            if record["kind"] == "client_block" or record["input"] == "gamerule random_tick_speed 3":
                with patch.dict(record, input="wrong"), self.assertRaises(ValueError):
                    check_update_lane(rows, "java-ref", result, "trace", compact=True)
        self.assertEqual(verify.call_count, 1)
