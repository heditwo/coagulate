"""Check the crafting inputs, authenticated menu preview and final inventory."""

import unittest
from unittest.mock import patch

from harness.diff import parity_crafting as crafting, parity_lab, parity_map, parity_schedule
from harness.diff import plan
from harness.diff.parity_fixtures import flat_steps
from harness.diff import parity_stonecutter as cutter
from harness.joinkit.wire import encode_varint


class CraftingTest(unittest.TestCase):
    def setUp(self):
        self.row = {"registry": "recipe", "id": "recipe/test", "entry": "minecraft:test",
                    "variant": "crafting_table", "pos": [8, 65, 8],
                    "details": {"ticks": [0, 1], "serializer": "minecraft:crafting_shaped",
                                "grid": [[None, {"id": "minecraft:oak_log"}]]}}
        result = {"id": "minecraft:oak_planks", "count": 4}
        self.enterContext(patch.object(crafting, "outputs", return_value={"minecraft:test": result}))
        self.enterContext(patch("harness.suite.parity_map.probes", return_value=[self.row]))
        self.case, self.owners, self.observe = parity_lab.prepare([self.row])
        self.steps = flat_steps(self.case)
        clock = plan.FREEZE_TIME
        for step in self.steps:
            command = str(step["input"])
            if command == "tick step 1":
                clock += 1
            if command == "time query gametime":
                step["output"] = f"The game time is {clock} tick(s)"
            if step["kind"] == "join":
                step["output"] = {"whitelist": "Added Probe to the whitelist", "spawned": True}
            if command.startswith("item replace "):
                step["output"] = "Replaced 1 slot(s) on Probe with [Oak Log]"
            if step["step"] in self.owners:
                item, count = ("oak_log", 1) if clock == plan.FREEZE_TIME else ("oak_planks", 4)
                step["output"] = f'Probe has the following entity data: [{{Slot:0b,id:"minecraft:{item}",count:{count}}}]'
            step["end_game_time"] = f"The game time is {clock} tick(s)"
        self.result = {"scenario": self.case["name"], "steps": self.steps,
                       "bots": {"Probe": {"errors": [], "disconnect_reason": None}}}

    def test_isolated_grid_and_result_swaps(self):
        row = dict(self.row, group="recipes")
        special = dict(row, details=dict(row["details"], serializer="minecraft:crafting_special_bannerduplicate"))
        batches = parity_schedule.queues([row, special, dict(row, id="other")])
        self.assertEqual([len(b) for b in batches["recipes/crafting_table"]], [1, 1])
        self.assertEqual([s["input"] for s in self.steps if s["kind"] == "click"],
                         [["Probe", 1, 2, 0, 2], ["Probe", 1, 0, 0, 2]])
        with self.assertRaises(ValueError):
            parity_lab.prepare([self.row, self.row])
        self.assertEqual(list(self.observe(self.case, self.owners, self.result)), parity_map.planned_reads(self.row))
        for index in self.owners:
            step = self.steps[index]
            for field, wrong in (("output", step["output"].replace("count:", "count:9")),
                                 ("end_game_time", "The game time is 42 tick(s)")):
                with patch.dict(step, {field: wrong}), self.assertRaises(ValueError):
                    self.observe(self.case, self.owners, self.result)

    def test_shield_requires_white_base_in_packet_and_inventory(self):
        self.row["details"].update(serializer=crafting.SHIELD,
                                   grid=[[{"id": "minecraft:shield"}, {"id": "minecraft:white_banner"}]])
        self.assertTrue(crafting.supported(self.row))
        with patch.object(crafting, "outputs", return_value={"minecraft:test": {"id": "minecraft:shield"}}):
            expected = crafting.expected_inventory(self.row, 1)
            reply = ('Probe has the following entity data: [{Slot:0b,id:"minecraft:shield",count:1,'
                     'components:{"minecraft:base_color":"white"}}]')
            self.assertEqual(crafting.results.player_inventory("Probe", reply), expected)
            self.assertNotEqual(crafting.results.player_inventory("Probe", reply.replace("white", "red")), expected)
        with patch.object(crafting.decoders.extra, "_component_types", return_value=["minecraft:base_color"]):
            for color in range(16):
                data = bytes([1, 4, 1, 0, 0, color])
                reader = crafting.wire.Reader(data)
                self.assertEqual(crafting.decoders.item_stack(reader), (4, 1, ("minecraft:base_color", color)))
                reader.end("stack")
            for length in range(len(data)):
                with self.assertRaises(crafting.wire.DecodeError):
                    crafting.decoders.item_stack(crafting.wire.Reader(data[:length]))
            for bad in (bytes([1, 4, 1, 0, 0, 16]), bytes([1, 4, 1, 0, 1, 0])):
                with self.assertRaises(crafting.wire.DecodeError):
                    crafting.decoders.item_stack(crafting.wire.Reader(bad))
            removed = crafting.decoders.item_stack(crafting.wire.Reader(bytes([1, 4, 0, 1, 0])))
            self.assertEqual(removed, (4, 1, ("removed", (0,))))

    def test_stonecutter_button_and_visible_order(self):
        self.row["variant"] = "stonecutter"
        self.row["details"].update(serializer="minecraft:stonecutting", grid=[[{"id": "minecraft:stone"}]])
        choices = {"minecraft:stone": [("other", ("item_stack", (3, 1, ()))),
                                       ("minecraft:test", ("item_stack", (4, 4, ())))]}
        with (patch.object(cutter, "choices", return_value=choices),
              patch.object(cutter, "button_packet_id", return_value=17),
              patch.object(cutter.inventory, "items", return_value={"minecraft:stone": {"protocol_id": 5}})):
            case, _, _ = parity_lab.prepare([self.row])
            steps = flat_steps(case)
            self.assertEqual([s["input"] for s in steps if s["kind"] == "click"],
                             [["Probe", 1, 0, 0, 2], ["Probe", 1, 1, 0, 2]])
            select, = [s for s in steps if s["kind"] == "send"]
            self.assertEqual(select["input"], ["Probe", "container_button_click", [["varint", 1], ["varint", 1]]])
            first, second = bytes([2, 5, 5, 3, 1, 0, 0]), bytes([2, 5, 5, 4, 4, 0, 0])

            def verify(button=1, entries=first + second):
                updates = [(0, {"hex": (bytes([0, 0, 2]) + entries).hex()})]
                clicks = [(select["step"], {"hex": bytes([17, 1, button]).hex()})]
                with patch.object(cutter.trace, "step_frames", side_effect=[updates, clicks]):
                    cutter.verify_selection(None, steps, self.row)

            verify()
            with self.assertRaisesRegex(ValueError, "selection"):
                verify(button=0)
            with self.assertRaisesRegex(ValueError, "choices"):
                verify(entries=second + first)

    def test_menu_identity_grid_and_preview_before_output_click(self):
        opened = next(s["step"] for s in self.steps if s["kind"] == "use_on")
        take = max(s["step"] for s in self.steps if s["kind"] == "click")
        menu = {"minecraft:crafting": {"protocol_id": 13}}
        items = {"minecraft:oak_planks": {"protocol_id": 4}, "minecraft:oak_log": {"protocol_id": 5}}

        def frame(name, data):
            packet = encode_varint(crafting.decoders.CLIENTBOUND["play"].index(name))
            return {"name": name, "hex": (packet + data).hex()}

        def verify(kind=13, count=4, source=5, index=take - 1):
            slots = bytes([count, 4, 0, 0, 0, 1, source, 0, 0]) + bytes(43)
            frames = [(opened, frame("open_screen", bytes([1, kind, 8, 0, 0]))),
                      (index, frame("container_set_content", bytes([1, 1, 46]) + slots + b"\0"))]
            with patch.object(crafting.trace, "step_frames", return_value=frames):
                crafting.verify_menu(None, self.steps, self.row)

        with (patch.object(crafting.inventory, "registry_entries", return_value=menu),
              patch.object(crafting.inventory, "items", return_value=items)):
            verify()
            for bad in (dict(kind=12), dict(count=3), dict(source=4), dict(index=take)):
                with self.assertRaises(ValueError):
                    verify(**bad)
