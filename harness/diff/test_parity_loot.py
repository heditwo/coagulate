"""Controls for named block loot rolls."""

from pathlib import Path
import unittest
from unittest.mock import patch

from harness.diff import parity_lab, parity_loot, parity_map, parity_schedule, plan
from harness.diff import parity_shearing as shearing
from harness.diff.parity_fixtures import flat_steps
from harness.joinkit.wire import Tag

EMPTY = '11, 65, 8 has the following block data: {x:11,y:65,z:8,id:"minecraft:barrel",Items:[]}'
STACK = '{Slot:0b,id:"minecraft:tuff",count:1}'
FULL = EMPTY.replace("[]", f"[{STACK}]")


class LootTest(unittest.TestCase):
    def setUp(self):
        table = "minecraft:blocks/tuff"
        self.row = {"registry": "loot_table", "id": "loot_table/blocks/tuff/roll", "entry": table,
                    "variant": "roll", "pos": [8, 65, 8], "details": {"context": "minecraft:block",
                    "ticks": [0], "random_sequence": table, "loot_seed": 123456789}}
        self.enterContext(patch("harness.suite.parity_map.probes", return_value=[self.row]))
        self.case, self.owners, self.observe = parity_lab.prepare([self.row])
        self.steps = flat_steps(self.case)
        for step in self.steps:
            if step["input"] == "time query gametime":
                step["output"] = f"The game time is {plan.FREEZE_TIME} tick(s)"
        self.fields = {field: self.steps[i] for i, (_, _, field) in self.owners.items()}
        self.fields["before"]["output"] = EMPTY
        self.fields["after"]["output"] = FULL
        self.fields["roll"]["output"] = "Dropped 1 [Tuff] from loot table minecraft:blocks/tuff"
        self.result = {"steps": self.steps, "bots": {}, "scenario": self.case["name"]}

    def read(self):
        return self.observe(self.case, self.owners, self.result)

    def test_seed_and_source_are_bound_to_the_generated_row(self):
        commands = [s["input"] for s in self.steps]
        reset = commands.index("random reset minecraft:blocks/tuff 123456789 false false")
        self.assertEqual(commands[reset + 1], "loot replace block 11 65 8 container.0 mine 8 65 8")
        with patch.dict(self.steps[reset], output="unknown"), self.assertRaises(ValueError):
            self.read()
        with self.assertRaises(parity_map.ManifestError):
            parity_lab.prepare([dict(self.row, details=dict(self.row["details"], loot_seed=0))])
        row = dict(self.row, group="loot")
        other = dict(row, details=dict(row["details"], context="minecraft:shearing"))
        batches = parity_schedule.queues([row, other, dict(row, id="other")])
        self.assertEqual([len(batch) for batch in batches["loot/roll"]], [1, 1])

    def test_empty_and_nonempty_results_require_matching_feedback(self):
        self.assertEqual(self.read(), {(self.row["id"], "live", 0): FULL})
        for field, value in (("before", FULL), ("after", EMPTY), ("after", FULL.replace("0b", "1b")),
                             ("after", FULL.replace("count:1", "count:0")), ("roll", "No loot"),
                             ("roll", "Dropped 1 [Tuff] from loot table minecraft:blocks/stone")):
            with patch.dict(self.fields[field], output=value), self.assertRaises(ValueError):
                self.read()
        with patch.dict(self.steps[-2], output="The game time is 58 tick(s)"), self.assertRaises(ValueError):
            self.read()
        self.fields["after"]["output"] = EMPTY
        self.fields["roll"]["output"] = "Dropped 0 items from loot table minecraft:blocks/tuff"
        self.assertEqual(list(self.read().values()), [EMPTY])

    def test_shearing_requires_parent_seed_and_exact_frozen_count(self):
        table = shearing.TABLE + "/brown"
        self.row.update(entry=table, details=dict(self.row["details"], context="minecraft:shearing", random_sequence=table))
        case, owners, observe = parity_lab.prepare([self.row])
        steps = flat_steps(case)
        result = {"steps": steps, "scenario": case["name"], "bots": {"Probe": {"errors": [], "disconnect_reason": None}}}
        for row in steps:
            row["end_game_time"] = f"The game time is {plan.FREEZE_TIME} tick(s)"
            if row["input"] == "time query gametime":
                row["output"] = row["end_game_time"]
            if row["kind"] == "join":
                row["output"] = {"whitelist": "Added Probe to the whitelist", "spawned": True}
        resets = [row for row in steps if str(row["input"]).startswith("random reset")]
        self.assertEqual([s["input"] for s in resets],
                         [f"random reset {key} 123456789 false false" for key in (table, shearing.TABLE)])
        self.assertEqual(list(observe(case, owners, result).values()), ["Test passed. Count: 5"])
        for row in resets + [steps[next(iter(owners))], steps[-3]]:
            with patch.dict(row, output="Test failed"), self.assertRaises(ValueError):
                observe(case, owners, result)

    def test_saved_shearing_requires_five_distinct_single_items_and_one_cow(self):
        self.row["entry"] = shearing.TABLE + "/brown"
        stack = Tag("compound", {"id": Tag("string", "minecraft:brown_mushroom"), "count": Tag("int", 1)})
        records = [((0, 0), True, {"id": Tag("string", "minecraft:item" if i else "minecraft:cow"),
                                  "UUID": Tag("int_array", [0, 0, 0, i]), "Item": stack}) for i in range(6)]
        shearing.verify_drops(self.row, records)
        for bad in (records[1:], records[:-1], records[:-1] + records[1:2]):
            with self.assertRaises(ValueError):
                shearing.verify_drops(self.row, bad)
        for bad in ({"id": Tag("string", "minecraft:red_mushroom")}, {"count": Tag("byte", 1)}):
            with patch.dict(stack.value, bad), self.assertRaises(ValueError):
                shearing.verify_drops(self.row, records)

    def test_missing_source_and_changed_saved_loot_fail(self):
        with (patch.object(parity_loot.anvil, "read_chunks", return_value={}),
              patch.object(parity_lab, "saved_state", return_value="minecraft:tuff") as state,
              patch.object(parity_loot.saved, "matches", return_value=True) as matches):
            parity_loot.verify_save(Path("."), self.row, self.read())
            matches.assert_called_once_with({}, {"input": "data get block 11 65 8", "output": FULL})
            matches.return_value = False
            with self.assertRaisesRegex(ValueError, "saved loot"):
                parity_loot.verify_save(Path("."), self.row, self.read())
            state.return_value = "minecraft:air"
            with self.assertRaisesRegex(ValueError, "source"):
                parity_loot.verify_save(Path("."), self.row, self.read())
