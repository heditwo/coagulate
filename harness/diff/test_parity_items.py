"""Controls for isolated item actions and their evidence."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from harness.diff import plan
from harness.diff.parity_fixtures import flat_steps
from harness.diff import parity_items as items, parity_lab, parity_map


class ItemTest(unittest.TestCase):
    def setUp(self):
        self.row = {"id": "item/stone/block", "registry": "item", "entry": "minecraft:stone", "class": "BlockItem",
                    "variant": "block", "pos": [8, 65, 8],
                    "details": {"seed": 123456789, "client": True, "ticks": [0, 1, 4, 20],
                                "player": "Probe", "feet": [8.5, 65, 10.5], "slot": 0, "hand": "minecraft:stone",
                                "action": {"use_on": ["Probe", 8, 65, 8]}, "target": "minecraft:stone"}}
        manifest = patch.object(items, "manifest_probes", return_value=[self.row])
        manifest.start()
        self.addCleanup(manifest.stop)

    def lane(self):
        scenario, owners, observe = parity_lab.prepare([self.row])
        steps = flat_steps(scenario)
        clock = plan.FREEZE_TIME
        for step in steps:
            command = str(step["input"])
            if command.startswith("tick step "):
                clock += int(command.split()[-1])
            if command == "time query gametime":
                step["output"] = f"The game time is {clock} tick(s)"
            elif command.startswith("forceload add "):
                x, _, z = self.row["pos"]
                step["output"] = f"Marked chunk [{x >> 4}, {z >> 4}] in minecraft:overworld to be force loaded"
            elif step["kind"] == "wait_ticks":
                step["output"] = None
            elif step["kind"] == "join":
                step["output"] = {"whitelist": "Added Probe to the whitelist", "spawned": True}
            elif command.startswith("fill "):
                step["output"] = "Successfully filled 35 block(s)"
            elif step["kind"] == "leave":
                step["output"] = "left"
            step["end_game_time"] = f"The game time is {clock} tick(s)"
            if step["step"] in owners:
                _, tick, field = owners[step["step"]]
                if field == "inventory":
                    step["output"] = 'Probe has the following entity data: [{Slot:0b,id:"minecraft:stone",count:1}]'
                    if self.row["details"]["hand"] is None:
                        step["output"] = "Probe has the following entity data: []"
                elif field == "pig":
                    step["output"] = ('Pig has the following entity data: {Tags:["item_target"],Pos:[8.5d,65.0d,8.5d],'
                                      'Motion:[0.0d,0.0d,0.0d],Rotation:[0.0f,0.0f],UUID:[I;1,2,3,4]}')
                else:
                    empty = self.row["variant"] != "block" or (not tick and field == "above")
                    step["output"] = "minecraft:air" if empty else "minecraft:stone"
        result = {"steps": steps, "bots": {"Probe": {"errors": []}}}
        return steps, lambda: observe(scenario, owners, result)

    def test_bad_prelude(self):
        steps, observe = self.lane()
        for index in range(5):
            with patch.dict(steps[index], output="Unknown command"), self.assertRaisesRegex(ValueError, f"step {index}"):
                observe()

    @patch.object(items.results, "block_states", return_value={"minecraft:air", "minecraft:stone"})
    def test_invalid_setup_wait_and_leave_replies(self, _):
        steps, observe = self.lane()
        self.assertEqual(len(observe()), 4)
        force = next(s for s in steps if str(s["input"]).startswith("forceload add "))
        fill = next(s for s in steps if str(s["input"]).startswith("fill "))
        join = next(s for s in steps if s["kind"] == "join")
        leave = next(s for s in steps if s["kind"] == "leave")
        failures = [(force, "Marked chunk [0, 1] in minecraft:overworld to be force loaded"),
                    (join, join["output"] | {"spawned": False}),
                    (join, join["output"] | {"whitelist": "Failed"}),
                    (fill, "Successfully filled 34 block(s)"), (leave, "Failed")]
        failures.extend((s, "Failed") for s in steps if s["kind"] == "wait_ticks")
        for step, reply in failures:
            with self.subTest(step=step["step"], reply=reply), patch.dict(step, output=reply), self.assertRaises(ValueError):
                observe()

    @patch.object(items.results, "block_states", return_value={"minecraft:air"})
    def test_empty_hand_use(self, _):
        self.row.update(id="item/air/air", variant="air", entry="minecraft:air")
        self.row["details"].update(action={"use_item": "Probe"}, hand=None, target=None)
        steps, observe = self.lane()
        self.assertEqual(len(observe()), 4)
        self.assertEqual([s["kind"] for s in steps if s["kind"] in ("hold", "slot", "use_item")],
                         ["slot", "use_item"])

    @patch.object(items.results, "block_states", return_value={"minecraft:air"})
    def test_pig_identity_and_position(self, _):
        self.row.update(id="item/stone/entity", variant="entity")
        self.row["details"].update(action={"interact": ["Probe", "minecraft:pig"]}, target="minecraft:pig")
        steps, observe = self.lane()
        self.assertEqual(len(observe()), 4)
        pigs = [s for s in steps if str(s["input"]).startswith("data get entity @e")]
        summon, = [s["input"] for s in steps if str(s["input"]).startswith("summon ")]
        self.assertEqual(summon, 'summon minecraft:pig 8 65 8 {Tags:["item_target"],NoAI:1b,UUID:[I;1,2,3,4]}')
        for pig in pigs:
            pig["output"] = pig["output"].replace("1,2,3,4", "9,2,3,4")
        with self.assertRaisesRegex(ValueError, "identity"):
            observe()
        for pig in pigs:
            pig["output"] = pig["output"].replace("9,2,3,4", "1,2,3,4")
        pigs[-1]["output"] = pigs[-1]["output"].replace("1,2,3,4", "1,2,3,5")
        with self.assertRaisesRegex(ValueError, "identity"):
            observe()
        pigs[0]["output"] = pigs[0]["output"].replace("8.5d", "9.5d")
        with self.assertRaisesRegex(ValueError, "position"):
            observe()

    @patch.object(items.results, "block_states", return_value={"minecraft:air"})
    def test_interaction_uses_observed_uuid_in_network_order(self, _):
        self.row.update(id="item/stone/entity", variant="entity")
        self.row["details"].update(action={"interact": ["Probe", "minecraft:pig"]}, target="minecraft:pig")
        steps, observe = self.lane()
        initial = observe()[self.row["id"], "live", 0]
        initial["pig"] = initial["pig"].replace("1,2,3,4", "-2147483648,-1,1,2147483647")
        with patch.object(items, "verify_client_blocks"), \
                patch.object(items.inventory, "missing_actions", return_value=[]) as check:
            items.verify_packets(Path("."), {"steps": steps, "server": "java-ref"}, initial)
            self.assertEqual(check.call_args.kwargs["target_uuid"], bytes.fromhex("80000000ffffffff000000017fffffff"))

    def test_packet_failure_preserves_all_save_checks(self):
        self.row["variant"] = "entity"
        reads = {(self.row["id"], "live", 0): {}}
        errors = []
        with (patch.object(items, "verify_packets", side_effect=ValueError("incomplete trace")),
              patch("harness.diff.parity_item_save.verify_inventory", side_effect=ValueError("wrong count")),
              patch("harness.diff.parity_item_save.verify_target", side_effect=ValueError("missing pig")),
              patch.object(parity_lab, "verify_save", side_effect=OSError("missing chunk"))):
            parity_lab.verify_item_lane(Path("."), [self.row], {}, "java-ref", errors, reads)
        self.assertEqual([e["error"] for e in errors], ["item packets: incomplete trace",
                                                       "saved inventory: wrong count", "saved blocks: missing chunk",
                                                       "saved target: missing pig"])

    def test_inventory_and_target_windows(self):
        with patch.object(items.results, "block_states", return_value={"minecraft:air", "minecraft:stone"}):
            steps, observe = self.lane()
            reads = observe()
            self.assertEqual(list(reads), parity_map.planned_reads(self.row))
            self.assertEqual([r["above"] for r in reads.values()], ["minecraft:air"] + 3 * ["minecraft:stone"])
            action = next(s for s in steps if s["kind"] == "use_on")
            with patch.dict(action, end_game_time=None), self.assertRaisesRegex(ValueError, "barrier"):
                observe()
            self.assertEqual(steps[action["step"] + 1]["input"], "tick step 1")
            action["output"] = "failed"
            with self.assertRaises(ValueError):
                observe()

    def test_mutated_manifest_and_multiple_items_fail(self):
        for change in ({"action": {"rcon": "stop"}}, {"hand": None}, {"client": 1}, {"slot": 1}):
            with self.assertRaises(ValueError):
                items.scenario([dict(self.row, details=self.row["details"] | change)])
        with self.assertRaises(ValueError):
            items.scenario([self.row, self.row])

    def test_empty_initial_hand_fails(self):
        steps, observe = self.lane()
        next(s for s in steps if s["input"] == "data get entity Probe Inventory")["output"] = "Probe has the following entity data: []"
        with self.assertRaisesRegex(ValueError, "inventory"):
            observe()

    def test_missing_action_packet_fails(self):
        steps, _ = self.lane()
        with patch.object(items, "verify_client_blocks"), patch.object(items.inventory, "missing_actions", return_value=[12]):
            with self.assertRaisesRegex(ValueError, "action packets"):
                items.verify_packets(Path("."), {"steps": steps, "server": "java-ref"}, {})

    @patch.object(items.results, "block_states", return_value={"minecraft:air", "minecraft:stone"})
    def test_saved_target_and_above_are_checked_separately(self, _):
        reads = self.lane()[1]()
        for states, y in ((["minecraft:air", "minecraft:stone"], 65), (["minecraft:stone", None], 66)):
            diffs = []
            with TemporaryDirectory() as folder, patch.object(parity_lab.anvil, "read_chunks", return_value={}), \
                    patch.object(parity_lab, "saved_state", side_effect=states):
                parity_lab.verify_save(Path(folder), [self.row], "coagulate", diffs, reads)
            self.assertEqual([d["pos"] for d in diffs], [[8, y, 8]])
            report = parity_map.batch_report([self.row], {"java-ref": reads, "coagulate": reads}, diffs)
            self.assertEqual(report["parity"][0]["status"], "missing" if y == 66 else "fail")
