"""Controls for the frozen entity observations."""

from copy import deepcopy
import unittest
from unittest.mock import patch

from harness.config import render
from harness.diff import parity_lab, parity_map, plan
from harness.diff.parity_fixtures import flat_steps


class SummonTest(unittest.TestCase):
    def setUp(self):
        self.probe = {"id": "entity_type/pig/summon", "entry": "minecraft:pig", "class": "Pig",
                      "registry": "entity_type", "variant": "summon", "pos": [16, 65, 16],
                      "details": {"seed": 123456789, "ticks": [0, 1, 4, 20], "client": False,
                                  "tag": "parity_1", "nbt": '{Tags:["parity_1"]}'}}
        self.scenario, self.owners, self.observe = parity_lab.prepare([self.probe])
        self.steps = self.responses(self.scenario)

    def responses(self, scenario):
        steps = flat_steps(scenario)
        tick = 42
        for step in steps:
            command = str(step["input"])
            if command.startswith("tick step"):
                tick += int(command.split()[-1])
                step["output"] = f"Stepping {command.split()[-1]} tick(s)"
            if command == "time query gametime":
                step["output"] = f"The game time is {tick} tick(s)"
            if command == "tick freeze":
                step["output"] = "The game is frozen"
            if command.startswith("summon "):
                step["output"] = "Summoned new Pig"
            if command.startswith("execute if entity"):
                step["output"] = "Test passed. Count: 1"
            if command.startswith("data get"):
                tag = command.rsplit("tag=", 1)[1][:-1]
                step["output"] = ('Pig has the following entity data: '
                                  '{Tags:["%s"],Pos:[16.5d,65d,16.5d],Motion:[0d,0d,0d],'
                                  'Rotation:[0f,0f],UUID:[I;1,2,3,4]}' % tag)
        return steps

    def reads(self):
        return self.observe(self.scenario, self.owners, {"steps": self.steps})

    def test_hostile_summons_keep_flat_online_settings_except_difficulty(self):
        hostile = dict(self.probe, id="entity_type/blaze/summon", entry="minecraft:blaze", **{"class": "Blaze"})
        scenario, _, _ = parity_lab.prepare([hostile])
        self.assertEqual(render.read_overrides(scenario["profile"]),
                         render.read_overrides("flat-online") | {"difficulty": "easy"})
        self.assertIn({"rcon": "gamerule spawn_mobs false", "phase": "prelude"}, plan.steps(scenario))

    def test_invalid_setup(self):
        for step in self.steps[:len(plan.PRELUDE)]:
            output = step["output"]
            step["output"] = "Unknown command"
            with self.assertRaisesRegex(ValueError, "prelude"):
                self.reads()
            step["output"] = output
        self.steps[-1]["errors"] = ["save failed"]
        with self.assertRaisesRegex(ValueError, "failed step"):
            self.reads()

    def test_reject_invalid_setup_step_and_flush_replies(self):
        for step in self.steps:
            if step["kind"] in ("wait_ticks", "save") or str(step["input"]).startswith(("forceload ", "tick step ")):
                output = step.pop("output")
                with self.assertRaises(ValueError):
                    self.reads()
                step["output"] = "Unknown command"
                with self.assertRaises(ValueError):
                    self.reads()
                step["output"] = output

    def test_all_four_windows(self):
        self.assertEqual(list(self.reads()), parity_map.planned_reads(self.probe))
        self.steps[-2]["output"] = "The game time is 63 tick(s)"
        with self.assertRaises(ValueError):
            self.reads()

    def test_replaced_entity_invalidates_lane(self):
        step = self.steps[max(self.owners)]
        step["output"] = step["output"].replace("1,2,3,4", "1,2,3,5")
        with self.assertRaisesRegex(ValueError, "identity changed"):
            self.reads()

    def test_failed_summon_invalidates_later_reads(self):
        self.steps[min(self.owners)]["output"] = "Unable to summon entity"
        with self.assertRaisesRegex(ValueError, "summon failed"):
            self.reads()

    def test_invalid_position_or_uuid_is_missing(self):
        step = self.steps[max(self.owners)]
        original = step["output"]
        for old, new in (("Motion", "Missing"), ("0d,0d,0d", "0d,0d,0f"), ("0d,0d,0d", "0d,0d"),
                         ("0f,0f", "1e39f,0f"), ("0f,0f", "0f,0d"), ("Rotation", "Missing")):
            step["output"] = original.replace(old, new)
            self.assertEqual(len(self.reads()), 3)
        for coordinate in ("65", "65f", "1e999d", '"65d"', "[]"):
            step["output"] = original.replace("65d", coordinate)
            self.assertEqual(len(self.reads()), 3)
        for uuid in ("I;1,2,3", "I;1,2,3,2147483648", "I;1,2,3,-2147483649", "L;1,2,3,4"):
            step["output"] = original.replace("I;1,2,3,4", uuid)
            self.assertEqual(len(self.reads()), 3)

    def test_two_probes_cannot_share_a_uuid(self):
        second = deepcopy(self.probe)
        second.update(id="entity_type/cow/summon", entry="minecraft:cow", pos=[16, 65, 48])
        second["details"].update(tag="parity_2", nbt='{Tags:["parity_2"]}')
        scenario, owners, observe = parity_lab.prepare([self.probe, second])
        steps = self.responses(scenario)
        with self.assertRaisesRegex(ValueError, "UUID reused"):
            observe(scenario, owners, {"steps": steps})

    def test_multiple_matches_cannot_be_hidden_by_limit(self):
        self.steps[max(self.owners) - 1]["output"] = "Test passed. Count: 2"
        self.assertEqual(len(self.reads()), 3)

    @patch("harness.diff.parity_summon.captured_labels")
    def test_vehicle_label_must_match_the_summon_reply(self, labels):
        for kind, label in (("acacia_chest_boat", "Acacia Boat with Chest"), ("bamboo_raft", "Bamboo Raft")):
            probe = dict(self.probe, id=f"entity_type/{kind}/summon", entry=f"minecraft:{kind}")
            scenario, owners, observe = parity_lab.prepare([probe])
            steps = self.responses(scenario)
            labels.return_value = {probe["entry"]: label}
            with self.assertRaisesRegex(ValueError, "wrong vehicle label"):
                observe(scenario, owners, {"steps": steps})
            for step in steps:
                if isinstance(step.get("output"), str):
                    step["output"] = step["output"].replace("Pig", label)
            reads = observe(scenario, owners, {"steps": steps})
            self.assertEqual(len(reads), 4)
            last = steps[max(owners)]
            last["output"] = last["output"].replace(label, "Pig")
            del reads[probe["id"], "live", 20]
            self.assertEqual(observe(scenario, owners, {"steps": steps}), reads)

    def test_changed_read_only_counted_once(self):
        lanes = {"java-ref": self.reads()}
        final = self.steps[max(self.owners)]
        final["output"] = final["output"].replace("65d", "63d")
        lanes["coagulate"] = self.reads()
        difference = {"probe_id": self.probe["id"], "phase": "live", "tick": 20,
                      "kind": "observation", "field": "output"}
        report = parity_map.batch_report([self.probe], lanes, [difference])
        self.assertEqual(report["differences"], [difference])
        self.assertEqual(report["parity"][0]["status"], "fail")
        self.assertEqual(report["parity"][0]["diffs"], 1)

    def test_unreadable_or_wrong_entity_is_missing(self):
        for output in ("No entity was found", "Pig has the following entity data: {",
                       'Pig has the following entity data: {Tags:["parity_2"],Pos:[0d,0d,0d]}'):
            self.steps[max(self.owners)]["output"] = output
            reads = self.reads()
            self.assertEqual(len(reads), 3)
            report = parity_map.batch_report([self.probe], {"java-ref": reads, "coagulate": reads}, [])
            self.assertEqual(report["missing_reads"], [(self.probe["id"], "live", 20)])
            self.assertEqual(report["parity"][0]["status"], "missing")

    def test_duplicate_tag_and_wrong_payload(self):
        other = deepcopy(self.probe)
        other.update(id="entity_type/cow/summon", entry="minecraft:cow", pos=[16, 65, 48])
        with self.assertRaises(ValueError):
            parity_lab.prepare([self.probe, other])
        other["details"]["tag"] = "parity_2"
        with self.assertRaises(ValueError):
            parity_lab.prepare([other])
