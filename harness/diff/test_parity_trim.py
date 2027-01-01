"""Smithing criteria require the preview, result and actual take action."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from harness.diff import parity_adventure, parity_trim as trim
from harness.joinkit import decoders, wire


class TrimTest(unittest.TestCase):
    def setUp(self):
        recipe = "minecraft:bolt_armor_trim_smithing_template_smithing_trim"
        case = {"advancement": trim.TRIM, "criterion": "armor_trimmed_" + recipe, "conditions": {"recipes": recipe}}
        self.probe = {"entry": "minecraft:recipe_crafted", "variant": "criterion", "id": "bolt",
                      "pos": [8, 65, 8], "details": {"criterion": case}}
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        (self.folder / "traces").mkdir()
        frames = []
        for kind, names in (("pattern", ["coast", "bolt"]), ("material", ["gold", "iron"])):
            raw = b"\x01" + wire.encode_string("minecraft:trim_" + kind) + b"\x02"
            raw += b"".join(wire.encode_string("minecraft:" + name) + b"\0" for name in names)
            frames.append({"state": "configuration", "dir": "s2c", "name": "registry_data", "hex": raw.hex()})
        (self.folder / "traces/Probe.jsonl").write_text("\n".join(map(json.dumps, frames)))

    def test_registry_order_and_packet_boundaries(self):
        self.assertEqual(trim.trim_ids(self.folder / "traces/Probe.jsonl", self.probe), (0, 1))
        with patch.object(decoders.extra, "_component_types", return_value=["minecraft:trim"]):
            data = bytes([1, 4, 1, 0, 0, 1, 2])
            self.assertEqual(decoders.item_stack(wire.Reader(data)), (4, 1, ("minecraft:trim", 0, 1)))
            for bad in [data[:i] for i in range(len(data))] + [data[:-1] + b"\0", data[:-2] + b"\0\1"]:
                with self.assertRaises(wire.DecodeError):
                    decoders.item_stack(wire.Reader(bad))

    def test_grid_and_inventory(self):
        with patch.object(parity_adventure.parity_map, "check_inputs"):
            case, owners = parity_adventure.scenario([self.probe])
        self.assertEqual(len(owners), 2)
        clicks = [s["click"] for s in case["steps"] if "click" in s]
        self.assertEqual([s[2:] for s in clicks], [[0, 0, 2], [1, 1, 2], [2, 2, 2], [3, 0, 2]])
        items = {name: {"protocol_id": i} for i, name in enumerate(trim.ingredients(self.probe))}
        slots = [(0, 1), (1, 1), (2, 1), (1, 1, ("minecraft:trim", 0, 1))] + [None] * 36
        reply = ('Probe has the following entity data: [{Slot:0b,id:"minecraft:iron_helmet",count:1,'
                 'components:{"minecraft:trim":{pattern:"minecraft:bolt",material:"minecraft:gold"}}}]')
        steps = [{"kind": "click", "input": click} for click in clicks]
        steps.append({"kind": "rcon", "input": "data get entity Probe Inventory", "output": reply})
        with (patch.object(trim.inventory, "items", return_value=items),
              patch.object(trim.inventory, "missing_actions", return_value=[]) as actions,
              patch.object(trim.parity_crafting, "menu_slots", return_value=slots),
              patch.object(trim.parity_item_save, "verify_inventory") as saved):
            self.assertEqual(list(trim.verify(self.folder, steps, self.probe)), [3])
            saved.assert_called_once()
            with patch.dict(steps[-1], output=reply.replace("bolt", "coast")), self.assertRaisesRegex(ValueError, "result"):
                trim.verify(self.folder, steps, self.probe)
            slots[3] = (1, 1, ("minecraft:trim", 1, 0))
            with self.assertRaisesRegex(ValueError, "preview"):
                trim.verify(self.folder, steps, self.probe)
            actions.return_value = [3]
            with self.assertRaisesRegex(ValueError, "action"):
                trim.verify(self.folder, steps, self.probe)
