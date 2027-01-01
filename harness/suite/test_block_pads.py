import itertools
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from .block_pads import CAPACITY, compact_batch
from .placement_reads import compact_rows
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
                add(record, input=f"setblock {x + 4} 67 {z} minecraft:barrier",
                    output=f"Changed the block at {x + 4}, 67, {z}")
        elif record["input"] not in ("setblock 8 65 8 minecraft:sand strict", "execute if block 8 65 8 minecraft:sand",
                                     "setblock 12 67 8 minecraft:barrier"):
            add(record)
    return result | {"steps": steps}


class BlockPads(unittest.TestCase):
    def test_cycle_layout_binds_original_inputs_and_ordered_execution_positions(self):
        rows = targets(3)
        placed = compact_batch(rows)
        sample = [row | {"group": "blocks"} for row in reversed(rows)]
        pads = [{"id": row["id"], "pos": row["pos"]} for row in placed]
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "0008"
            selection = folder.parent / "selection.json"
            layout = folder.parent / "0008-layout.json"
            self.assertEqual(compact_rows(folder, rows), placed)
            selection.write_text(json.dumps({"probes": sample}))
            with self.assertRaisesRegex(ValueError, "Missing compact"):
                compact_rows(folder, rows)
            for bad in (pads[::-1], pads[:-1], [pads[0] | {"pos": [8.0, 65, 8]}, *pads[1:]],
                        [pads[0], pads[1] | {"pos": rows[1]["pos"]}, pads[2]]):
                layout.write_text(json.dumps(bad))
                with self.assertRaisesRegex(ValueError, "layout"):
                    compact_rows(folder, rows)
            layout.write_text(json.dumps(pads))
            self.assertEqual(compact_rows(folder, rows), placed)
            for bad in (sample[:-1], sample + sample[:1], [sample[0] | {"group": "items"}, *sample[1:]],
                        [sample[0] | {"pos": placed[2]["pos"]}, *sample[1:]]):
                selection.write_text(json.dumps({"probes": bad}))
                with self.assertRaisesRegex(ValueError, "sample"):
                    compact_rows(folder, rows)
            selection.unlink()
            with self.assertRaisesRegex(ValueError, "Missing compact"):
                compact_rows(folder, rows)

    def test_scheduled_batch_requires_the_same_slot_queue_index_and_probe_order(self):
        rows = targets(2)
        placed = compact_batch(rows)
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "0002"
            sample = [row | {"group": "blocks"} for row in targets(3)]
            (folder.parent / "selection.json").write_text(json.dumps({"probes": sample}))
            pads = [{"id": row["id"], "pos": row["pos"]} for row in placed]
            (folder.parent / "0002-layout.json").write_text(json.dumps(pads))
            path = folder.parent / "schedule.json"
            batch = dict(queue="blocks/random_tick", index=1, probes=[r["id"] for r in rows])
            earlier = [dict(queue="blocks/update", index=0, probes=["block/4/update"]),
                       dict(queue=batch["queue"], index=0, probes=[sample[-1]["id"]])]
            path.write_text(json.dumps([*earlier, batch]))
            self.assertEqual(compact_rows(folder, rows), placed)
            reordered = [*earlier, batch | {"index": 2}, batch | {"probes": ["isolated"]}]
            path.write_text(json.dumps(reordered))
            self.assertEqual(compact_rows(folder, rows), placed)
            for bad in (earlier, [*earlier, batch, batch], [*earlier, batch | {"index": True}],
                        [*earlier, batch, batch | {"index": 2, "probes": ["a", "b", "c"]}],
                        [*earlier, batch | {"index": 0}], [*earlier, batch | {"index": 2}],
                        [*earlier, batch | {"queue": "blocks/water"}],
                        [*earlier, batch | {"probes": batch["probes"][::-1]}]):
                path.write_text(json.dumps(bad))
                with self.assertRaises(ValueError):
                    compact_rows(folder, rows)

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
