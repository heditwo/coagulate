"""Controls for inventory advancement observations and packet evidence."""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from harness.diff import parity_advancements as criteria, parity_lab, parity_map, plan


class InventoryCriteriaTest(unittest.TestCase):
    def setUp(self):
        self.definitions = {"minecraft:story/mine_diamond": {"criteria": {"diamond": {}}, "requirements": [["diamond"]]},
                            "minecraft:recipes/root": {"criteria": {"impossible": {}}, "requirements": [["impossible"]]}}
        definitions = patch.object(criteria, "advancement_definitions", return_value=self.definitions)
        definitions.start()
        self.addCleanup(definitions.stop)
        self.row = {"registry": "trigger_type", "entry": "minecraft:inventory_changed", "pos": [8, 65, 8],
                    "variant": "criterion", "id": "trigger_type/inventory_changed/minecraft:story/mine_diamond/diamond/criterion",
                    "details": {"award": True, "ticks": [0, 1], "criterion": {
                        "advancement": "minecraft:story/mine_diamond", "criterion": "diamond",
                        "conditions": {"items": [{"items": "minecraft:diamond"}]}}}}
        self.case, self.owners, self.read = parity_lab.prepare([self.row])
        self.result, self.grant = self.diamond_lane(self.case)
        self.steps = self.result["steps"]

    def diamond_lane(self, case):
        steps = plan.expected(case)
        grant = None
        clock = 34
        joined = False
        for step in steps:
            command = step["input"]
            output = step.get("expect")
            if command == "tick step 1":
                clock += 1
            if command == "time query gametime":
                output = f"The game time is {clock} tick(s)"
            elif step["phase"] == "prelude":
                _, name, value = command.split()
                output = f"Game rule {name} is now set to {value}"
            elif step["kind"] == "join":
                joined = True
                output = {"spawned": True, "whitelist": "Added Probe to the whitelist"}
            elif command == "give Probe minecraft:diamond":
                output = "Gave 1 [Diamond] to Probe"
                grant = step["step"]
            step["output"] = output
            if joined:
                step["end_game_time"] = f"The game time is {clock} tick(s)"
        return {"scenario": case["name"], "server": "java-ref", "steps": steps,
                "bots": {"Probe": {"errors": [], "disconnect_reason": None}}}, grant

    def test_join_requires_both_selector_polarities_and_saved_tick_award(self):
        name = "minecraft:recipes/decorations/crafting_table"
        criterion = "unlock_right_away"
        row = dict(self.row, entry="minecraft:tick", details={"award": True, "ticks": [0, 1],
                   "criterion": {"advancement": name, "criterion": criterion, "conditions": {}}})
        self.definitions[name] = {"criteria": {criterion: {}, "has_the_recipe": {}},
                                  "requirements": [[criterion, "has_the_recipe"]]}
        with patch.object(parity_map, "check_inputs") as check:
            case, owners, observe = parity_lab.prepare([row])
            check.assert_called_once_with([row])
        result, grant = self.diamond_lane(case)
        self.assertIsNone(grant)
        reads = observe(case, owners, result)
        self.assertEqual(list(reads.values()), [True, True])
        controls = [step for step in result["steps"] if "has_the_recipe" in str(step["input"])]
        self.assertEqual([s["output"] for s in controls], [criteria.NO, criteria.YES] * 2)
        for step in controls:
            with patch.dict(step, output="Unknown command"), self.assertRaises(ValueError):
                observe(case, owners, result)
        saved = {"DataVersion": 5141, name: {"criteria": {criterion: "2026-12-28 11:22:54 +0000"}, "done": True}}
        with (patch.object(criteria, "authenticated_profile", return_value="abc"),
              patch.object(criteria.unlocks, "verify_saved_book") as book,
              patch("harness.diff.parity_join_award.verify_packets", return_value=1798456974554),
              patch.object(Path, "read_text", return_value=json.dumps(saved))):
            criteria.verify_lane(Path("."), [row], result, reads, [])
            book.assert_called_once_with(Path("."), "abc", {})
            with patch.dict(reads, {(row["id"], "live", 0): False}), self.assertRaises(ValueError):
                criteria.verify_lane(Path("."), [row], result, reads, [])

    def test_only_matching_sequences_and_simple_predicates(self):
        for item in (["minecraft:iron_ingot"], "minecraft:diamond\nstop"):
            with patch.dict(self.row["details"]["criterion"], conditions={"items": [{"items": item}]}):
                with self.assertRaises(ValueError):
                    parity_lab.prepare([self.row])
        other = dict(self.row, details=dict(self.row["details"], criterion={
            "advancement": "minecraft:story/smelt_iron", "criterion": "iron",
            "conditions": {"items": [{"items": "minecraft:iron_ingot"}]}}))
        self.assertEqual(criteria.select_item([self.row, other], "minecraft:diamond"), [self.row])
        self.assertEqual(criteria.select_item([self.row, other], "minecraft:air"), [])
        for probes in ([self.row, self.row], [self.row, other]):
            with self.assertRaises(ValueError):
                parity_lab.prepare(probes)

    def test_final_item_separates_incomplete_and_complete_reads(self):
        items = [{"items": f"minecraft:{color}_froglight"} for color in ("ochre", "pearlescent", "verdant")]
        for conditions, count in (({"items": items}, 3), ({"slots": {"occupied": {"min": 10}}}, 10)):
            with patch.dict(self.row["details"]["criterion"], conditions=conditions):
                case, owners = criteria.scenario([self.row])
                first, last = owners
                grants = [(i, step["rcon"]) for i, step in enumerate(plan.steps(case))
                          if step.get("rcon", "").startswith("give Probe ")]
                self.assertEqual(len(grants), count)
                self.assertEqual(len({command for _, command in grants}), count)
                self.assertLess(grants[-2][0], first)
                self.assertLess(first, grants[-1][0])
                self.assertLess(grants[-1][0], last)
        for conditions in ({"items": items * 2}, {"slots": {"occupied": {"min": 11}}},
                           {"items": items, "player": {}}, {"items": []}):
            with patch.dict(self.row["details"]["criterion"], conditions=conditions), self.assertRaises(ValueError):
                criteria.scenario([self.row])

    def test_tag_uses_first_generated_member(self):
        tag = "#minecraft:diamond_tool_materials"
        tags = {}
        with (patch.dict(self.row["details"]["criterion"], conditions={"items": [{"items": tag}]}),
              patch.object(criteria, "item_registry", return_value=({"minecraft:diamond"}, tags))):
            for choices in (None, [], ["minecraft:invalid"]):
                tags[tag] = choices
                with self.assertRaisesRegex(ValueError, "no generated item"):
                    criteria.scenario([self.row])
            tags[tag] = ["minecraft:diamond"]
            self.assertEqual(criteria.select_item([self.row], tag), [self.row])
            self.assertEqual(criteria.scenario([self.row])[0], self.case)

    def test_frozen_reads_and_setup(self):
        first, last = self.owners
        self.assertEqual(self.steps[last]["input"],
                         "execute if entity @a[name=Probe,advancements={minecraft:story/mine_diamond={diamond=true}}]")
        self.assertEqual(self.read(self.case, self.owners, self.result),
                         dict(zip(parity_map.planned_reads(self.row), (False, True))))
        for i, change in [(0, {"output": None}), (3, {"output": "Unknown command"}),
                          (self.grant, {"output": "Unknown item"}), (last, {"end_game_time": "The game time is 34 tick(s)"}),
                          (first + 1, {"output": "The game time is 35 tick(s)"}), (-1, {"output": "Failed"})]:
            with patch.dict(self.steps[i], change), self.assertRaises(ValueError):
                self.read(self.case, self.owners, self.result)
        with patch.dict(self.steps[last], output="Unknown command"):
            self.assertEqual(len(self.read(self.case, self.owners, self.result)), 1)

    def test_clock_and_grant_require_frozen_barriers(self):
        clock = next(step for step in self.steps
                     if step["phase"] != "prelude" and step["input"] == "time query gametime")
        for step in (clock, self.steps[self.grant]):
            for barrier in (None, "The game time is 35 tick(s)"):
                with self.subTest(command=step["input"], barrier=barrier), patch.dict(step):
                    if barrier is None:
                        del step["end_game_time"]
                    else:
                        step["end_game_time"] = barrier
                    with self.assertRaises(ValueError):
                        self.read(self.case, self.owners, self.result)

    def test_impossible_requires_inverse_selector_and_real_diamond_award(self):
        row = dict(self.row, variant="impossible", entry="minecraft:impossible",
                   details={"award": False, "ticks": [0, 1], "criterion": {
                       "advancement": "minecraft:recipes/root", "criterion": "impossible", "conditions": {}}})
        with patch.object(parity_map, "check_inputs") as check:
            case, owners, read = parity_lab.prepare([row])
            check.assert_called_once_with([row])
        result, grant = self.diamond_lane(case)
        steps = result["steps"]
        reads = read(case, owners, result)
        self.assertEqual(list(reads.values()), [False, False])
        for index in owners:
            self.assertIn("impossible=false", steps[index + 1]["input"])
            with patch.dict(steps[index + 1], output=criteria.NO), self.assertRaises(ValueError):
                read(case, owners, result)
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root)
            save = folder / "world/players/advancements/abc.json"
            save.parent.mkdir(parents=True)
            stamp = "2026-12-28 11:22:54 +0000"
            data = {"DataVersion": 5141, "minecraft:story/mine_diamond": {"criteria": {"diamond": stamp}, "done": True}}
            save.write_text(json.dumps(data))
            award = (grant, 1798456974554)
            packets = {criteria.target(self.row): award}
            with patch.object(criteria, "awards", return_value=("abc", packets)):
                errors = []
                criteria.verify_lane(folder, [row], result, reads, errors)
                self.assertEqual(errors, [])
                with patch.dict(packets, {criteria.target(row): award}), self.assertRaisesRegex(ValueError, "impossible"):
                    criteria.verify_lane(folder, [row], result, reads, [])
                with patch.dict(packets, clear=True):
                    criteria.verify_lane(folder, [row], result, reads, errors)
                    self.assertEqual(len(errors), 1)
                impossible = {"criteria": {"impossible": stamp}, "done": True}
                save.write_text(json.dumps(data | {"minecraft:recipes/root": impossible}))
                with self.assertRaisesRegex(ValueError, "impossible"):
                    criteria.verify_lane(folder, [row], result, reads, [])

    def test_consumption_requires_action_window_and_saved_use(self):
        name, criterion = "minecraft:husbandry/balanced_diet", "pufferfish"
        self.definitions[name] = {"criteria": {criterion: {}, "apple": {}}, "requirements": [[criterion], ["apple"]]}
        row = dict(self.row, entry="minecraft:consume_item", details={"award": True, "ticks": [0, 1],
                   "criterion": {"advancement": name, "criterion": criterion,
                                 "conditions": {"item": {"items": "minecraft:pufferfish"}}}})
        with patch.object(parity_map, "check_inputs"):
            case, owners, observe = parity_lab.prepare([row])
        result, _ = self.diamond_lane(case)
        steps = result["steps"]
        use, = [s["step"] for s in steps if s["kind"] == "use_item"]
        self.assertEqual(steps[use + 1]["input"], 45)
        reads = observe(case, owners, result)
        self.assertEqual(list(reads.values()), [False, True])
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        players = folder / "world/players"
        for kind in ("stats", "advancements"):
            (players / kind).mkdir(parents=True)
        saved = {"DataVersion": 5141, name: {"criteria": {criterion: "2026-12-28 11:22:54 +0000"}, "done": False}}
        (players / "advancements/abc.json").write_text(json.dumps(saved))
        stats = players / "stats/abc.json"
        stats.write_text(json.dumps({"DataVersion": 5141, "stats": {"minecraft:used": {"minecraft:pufferfish": 1}}}))
        packets = {}
        with (patch.object(criteria, "awards", return_value=("abc", packets)),
              patch.object(criteria.inventory, "missing_actions", return_value=[]) as actions):
            for index in (use - 1, use, use + 1, use + 2):
                packets[name, criterion] = (index, 1798456974554)
                errors = []
                criteria.verify_lane(folder, [row], result, reads, errors)
                self.assertEqual(bool(errors), index not in (use, use + 1))
            actions.return_value = [use]
            with self.assertRaisesRegex(ValueError, "use packet"):
                criteria.verify_lane(folder, [row], result, reads, [])
            actions.return_value = []
            stats.write_text(stats.read_text().replace(": 1}", ": true}"))
            with self.assertRaisesRegex(ValueError, "use count"):
                criteria.verify_lane(folder, [row], result, reads, [])

    def test_completion_requires_one_criterion_in_each_group(self):
        self.definitions["test:grouped"] = {"criteria": dict.fromkeys("abc"), "requirements": [["a", "b"], ["c"]]}
        for keys, done in (("ab", False), ("c", False), ("ac", True), ("bc", True)):
            progress = dict.fromkeys(keys, "2026-12-28 11:22:54 +0000")
            entry = {"criteria": progress, "done": done}
            saved = {"DataVersion": 5141, "test:grouped": entry}
            self.assertEqual(len(criteria.saved_progress(saved)), len(keys))
            with patch.dict(entry, done=not done), self.assertRaisesRegex(ValueError, "completion"):
                criteria.saved_progress(saved)
            with patch.dict(progress, d=progress[keys[0]]), self.assertRaisesRegex(ValueError, "unknown"):
                criteria.saved_progress(saved)

    def test_invalid_advancement_saves(self):
        name, key = criteria.target(self.row)
        stamp = "2026-12-28 11:22:54 +0000"
        progress = {key: stamp}
        entry = {"criteria": progress, "done": True}
        reads = self.read(self.case, self.owners, self.result)
        awards = {(name, key): (self.grant, 1798456974554)}
        with patch.object(criteria, "awards", return_value=("abc", awards)):
            for version, record in (
                    (5141.0, entry), (5140, entry),
                    (5141, {"criteria": progress}),
                    (5141, entry | {"done": 1}), (5141, entry | {"done": "true"}),
                    (5141, entry | {"done": False}),
                    (5141, entry | {"criteria": {key: None}}),
                    (5141, entry | {"criteria": {key: "2026-12-28 11:22:54 Z"}}),
                    (5141, entry | {"criteria": {key: "2026-12-28 11:22:54 +00:00"}}),
                    (5141, entry | {"criteria": {**progress, "other": "bad timestamp"}})):
                data = json.dumps({"DataVersion": version, name: record})
                with (self.subTest(save=data), patch.object(Path, "read_text", return_value=data),
                      self.assertRaises(ValueError)):
                    criteria.verify_lane(Path("."), [self.row], self.result, reads, [])

    def test_packet_and_save_required_even_for_equal_selectors(self):
        name, key = criteria.target(self.row)
        stamp = "2026-12-28 11:22:54 +0000"
        reads = self.read(self.case, self.owners, self.result)
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root)
            save = folder / "world/players/advancements/abc.json"
            save.parent.mkdir(parents=True)
            with self.assertRaisesRegex(ValueError, "incomplete advancement trace"):
                criteria.verify_lane(folder, [self.row], self.result, reads, [])
            for index, date, before, after, valid in (
                    (self.grant, stamp, False, True, True), (self.grant - 1, stamp, False, True, False),
                    (self.grant + 1, stamp, False, True, False), (None, stamp, False, True, False),
                    (self.grant, None, False, True, False), (self.grant, stamp, True, True, False),
                    (self.grant, stamp.replace(":54 ", ":55 "), False, True, False),
                    (self.grant, stamp, False, False, False)):
                progress = {} if date is None else {key: date}
                save.write_text(json.dumps({"DataVersion": 5141, name: {"criteria": progress, "done": bool(progress)}}))
                values = dict(zip(reads, (before, after)))
                errors = []
                awards = {} if index is None else {(name, key): (index, 1798456974554)}
                with patch.object(criteria, "awards", return_value=("abc", awards)):
                    criteria.verify_lane(folder, [self.row], self.result, values, errors)
                report = parity_map.batch_report([self.row], {"java-ref": values, "coagulate": values}, errors)
                self.assertEqual(report["parity"][0]["status"], "pass" if valid else "missing")
