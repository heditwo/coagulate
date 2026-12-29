"""Check parity batch boundaries and queue rotation with synthetic probes."""

import unittest
from itertools import combinations

from harness.diff.parity_schedule import checked_schedule, queues, schedule


def inventory(name, *items):
    criterion = {"advancement": "minecraft:story/" + name, "criterion": name,
                 "conditions": {"items": [{"items": "minecraft:" + item} for item in items]}}
    return {"group": "advancements", "id": name, "registry": "trigger_type",
            "entry": "minecraft:inventory_changed", "variant": "criterion",
            "details": {"ticks": [0, 1], "award": True, "criterion": criterion}}


class ParityScheduleTest(unittest.TestCase):
    def test_schedule_partitions_selected_ids_exactly_once(self):
        a, b = {"id": "a"}, {"id": "b"}
        selected = [row | {"group": "items"} for row in (a, b)]
        self.assertEqual(checked_schedule(selected, {"items/air": [[a]]}, {"b": "no runner"}),
                         [("items/air", 0, [a])])
        for batches, unsupported in (([[a], [a]], {}), ([[a]], {}), ([[a], [b]], {"a": "no runner"}),
                                     ([[a]], {"unknown": "no runner"}), ([[], [a, b]], {})):
            with self.subTest(batches=batches, unsupported=unsupported), self.assertRaises(ValueError):
                checked_schedule(selected, {"items/air": batches}, unsupported)

    def test_debug_batch_limit(self):
        plan = [{"group": "blocks", "variant": "debug", "id": str(i), "pos": [i * 2, 70, 1]} for i in range(257)]
        batches = queues(plan)["blocks/debug"]
        self.assertEqual(sorted(map(len, batches)), [65, 96, 96])
        self.assertCountEqual([row["id"] for batch in batches for row in batch], [str(i) for i in range(257)])
        self.assertTrue(all(row["group"] == "blocks" for row in plan))

    def test_timed_pads_keep_a_gap_and_randomize_batch_order(self):
        plan = [{"group": "blocks", "variant": "water", "id": str(i), "pos": [8, 65, 8 + 16 * i]}
                for i in [1, 0, *range(2, 96, 2)]]
        batches = queues(plan, 42)["blocks/water"]
        self.assertEqual(batches, queues(plan[::-1], 42)["blocks/water"])
        self.assertNotEqual(batches, queues(plan, 43)["blocks/water"])
        self.assertCountEqual([p["id"] for batch in batches for p in batch], [p["id"] for p in plan])
        for batch in batches:
            self.assertLessEqual(len(batch), 8)
            for left, right in zip(batch, batch[1:]):
                self.assertGreaterEqual(right["pos"][2] - left["pos"][2], 32)

    def test_nearby_targets_share_a_teleport_across_region_boundaries(self):
        pads = [(248, 8), (248, 200), (280, 8), (264, 8), (280, 24)]
        for variant in ("gravity", "water", "update"):
            rows = [{"id": str(i), "group": "blocks", "variant": variant, "pos": [x, 65, z]}
                    for i, (x, z) in enumerate(pads)]
            batches = queues(rows, 42)["blocks/" + variant]
            self.assertCountEqual([r["id"] for batch in batches for r in batch], [r["id"] for r in rows])
            first = next(batch for batch in batches if batch[0]["id"] == "0")
            self.assertEqual([p["id"] for p in first[:2]], ["0", "2"])
            for batch in batches:
                for a, b in combinations(batch, 2):
                    self.assertGreaterEqual(max(abs(x - y) for x, y in zip(a["pos"], b["pos"])), 32)
            with self.assertRaisesRegex(ValueError, "duplicate block pad"):
                queues(rows + [rows[0] | {"id": "duplicate"}])

    def test_adjacent_placements_can_fill_later_batches(self):
        rows = [{"id": str(i), "entry": "test:block", "pos": [8, 65, 8 + 16 * i],
                 "group": "blocks", "variant": "placement"} for i in range(16)]
        batches = queues(rows, 42)
        self.assertEqual(batches, queues(rows[::-1], 42))
        self.assertEqual([len(batch) for batch in batches["blocks/placement"]], [8, 8])
        for _, _, batch in checked_schedule(rows, batches, {}):
            for left, right in combinations(batch, 2):
                self.assertGreaterEqual(abs(left["pos"][2] - right["pos"][2]), 32)

    def test_placement_batch_count_does_not_change_debug_order(self):
        rows = [{"id": str(i), "entry": "test:block", "pos": [8, 65, 8 + 16 * i],
                 "group": "blocks", "variant": "placement"} for i in range(80)]
        debug = [{"group": "blocks", "variant": "debug", "id": f"d{i}", "pos": [i * 2, 70, 1]}
                 for i in range(400)]
        self.assertEqual(queues(rows + debug, 42)["blocks/debug"], queues(debug, 42)["blocks/debug"])

    def test_compact_update_isolates_observed_cleanup_failure(self):
        rows = [{"id": f"block/{i}/update", "group": "blocks", "variant": "update",
                 "details": {"state": "minecraft:stone"}} for i in range(26)]
        rows[12]["details"]["state"] = "minecraft:piston[extended=true,facing=east]"
        batches = queues(rows, compact=True)["blocks/update"]
        self.assertEqual([len(batch) for batch in batches], [1, 25])
        self.assertEqual(batches[0][0]["id"], rows[12]["id"])
        self.assertCountEqual([p["id"] for batch in batches for p in batch], [p["id"] for p in rows])

    def test_isolated_probes(self):
        for group, variant in (("items", "air"), ("items", "block"), ("items", "entity"),
                               ("blocks", "random_tick"), ("gametests", "none"), ("portals", "transfer")):
            with self.subTest(group=group, variant=variant):
                rows = [{"id": name, "variant": variant} for name in ("first", "second")]
                self.assertEqual(queues([row | {"group": group} for row in rows]),
                                 {f"{group}/{variant}": [[rows[0]], [rows[1]]]})

    def test_unsupported_fire_and_wire_do_not_invalidate_other_placements(self):
        items = ("stone", "fire", "redstone_wire", "fire", "dirt")
        rows = [{"id": str(i), "entry": "minecraft:" + name, "pos": [i * 32, 65, 8],
                 "group": "blocks", "variant": "placement"} for i, name in enumerate(items)]
        batches = queues(rows, 42)["blocks/placement"]
        self.assertCountEqual([[p["id"] for p in batch] for batch in batches], [["0", "4"], ["1"], ["2"], ["3"]])
        debug = queues([row | {"variant": "debug"} for row in rows])["blocks/debug"]
        self.assertEqual(len(debug), 1)

    def test_inventory_batches_follow_ordered_grants(self):
        plan = [inventory("first", "diamond", "stone"),
                inventory("reversed", "stone", "diamond"),
                {"group": "advancements", "id": "recipe", "variant": "criterion",
                 "entry": "minecraft:recipe_unlocked",
                 "details": {"criterion": {"conditions": {"recipes": "minecraft:diamond_block"}}}},
                inventory("second", "diamond", "stone"),
                inventory("single", "diamond")]
        batches = queues(plan)
        self.assertEqual({key: [[row["id"] for row in batch] for batch in rows]
                          for key, rows in batches.items()},
                         {"advancements/inventory": [["first", "second"], ["reversed"], ["single"]],
                          "advancements/recipe_unlock": [["recipe"]]})

    def test_unsupported_probes_remain_unscheduled(self):
        plan = [{"group": "dimensions", "variant": "travel", "id": "travel"},
                {"group": "advancements", "variant": "criterion", "id": "jump",
                 "entry": "minecraft:location"},
                {"group": "advancements", "variant": "criterion", "id": "already_unlocked",
                 "entry": "minecraft:recipe_unlocked",
                 "details": {"criterion": {"conditions": {"recipes": "minecraft:crafting_table"}}}}]
        batches = queues(plan)
        self.assertEqual(batches, {})
        self.assertEqual(list(schedule(batches)), [])

    def test_bad_criteria_do_not_block_independent_probes(self):
        bad_recipe = inventory("invalid_recipe") | {"entry": "minecraft:recipe_unlocked"}
        bad_items = inventory("invalid_items", "stone", "stone")
        valid = inventory("valid", "stone")
        unsupported = {}
        batches = queues([bad_recipe, valid, bad_items], unsupported=unsupported)
        self.assertEqual(set(unsupported), {"invalid_recipe", "invalid_items"})
        self.assertIn("distinct items", unsupported["invalid_items"])
        self.assertEqual([row["id"] for _, _, batch in schedule(batches) for row in batch], ["valid"])

    def test_deadline_order_keeps_first_wave_and_original_batch_indices(self):
        batches = {"a": [[1], [2], [3, 4]], "b": [[5, 6], [7, 8, 9], [10, 11]]}
        self.assertEqual(list(schedule(batches)), [
            ("a", 0, [1]), ("b", 0, [5, 6]), ("b", 1, [7, 8, 9]),
            ("a", 2, [3, 4]), ("b", 2, [10, 11]), ("a", 1, [2]),
        ])

    def test_round_robin_covers_each_queue_once(self):
        batches = {"items/air": [[{"id": name}] for name in ("a", "b", "c")],
                   "blocks/random_tick": [[{"id": name}] for name in ("d", "e")],
                   "entities/summon": [[{"id": "f"}]]}
        actual = [(key, index, batch[0]["id"]) for key, index, batch in schedule(batches)]
        self.assertEqual(actual, [
            ("blocks/random_tick", 0, "d"), ("entities/summon", 0, "f"), ("items/air", 0, "a"),
            ("blocks/random_tick", 1, "e"), ("items/air", 1, "b"),
            ("items/air", 2, "c"),
        ])
