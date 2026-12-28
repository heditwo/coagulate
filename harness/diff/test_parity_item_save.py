"""Check saved player inventory against the final live item observation."""

import gzip
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import UUID

from harness.diff import parity_item_save, parity_items
from harness.diff.test_rules import named_nbt

PROFILE = UUID("12345678-9abc-4def-8123-456789abcdef")
STACK = {"Slot": ("byte", 0), "id": "minecraft:iron_pickaxe", "count": 1,
         "components": {"minecraft:damage": 3}}


class ItemSaveTest(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.path = self.folder / "world/players/data" / f"{PROFILE}.dat"
        self.path.parent.mkdir(parents=True)
        self.enterContext(patch.object(parity_item_save, "complete_trace", return_value=True))
        self.enterContext(patch.object(parity_item_save, "login_identity", return_value=(PROFILE, 7)))
        self.probe = {"id": "item/iron_pickaxe/block", "details": {"ticks": list(parity_items.TICKS)}}
        self.reads = {}
        for tick in parity_items.TICKS:
            damage = 3 if tick == parity_items.TICKS[-1] else 2
            output = ('Probe has the following entity data: [{Slot:0b,id:"minecraft:iron_pickaxe",count:1,'
                      'components:{"minecraft:damage":%d}}]' % damage)
            self.reads[self.probe["id"], "live", tick] = {"inventory": output}

    def save(self, inventory, profile=PROFILE, version=5141):
        data = {"DataVersion": version}
        if inventory is not None:
            data["Inventory"] = inventory
        uuid_tag = b"\x0b\x00\x04UUID\x00\x00\x00\x04" + profile.bytes
        self.path.write_bytes(gzip.compress(named_nbt(data)[:-1] + uuid_tag + b"\x00"))

    def verify(self):
        parity_item_save.verify_inventory(self.folder, self.probe, self.reads)

    def test_target_uses_final_pig_read_and_keeps_item_attribution(self):
        probe = self.probe | {"id": "item/glass_bottle/entity", "entry": "minecraft:glass_bottle",
                              "variant": "entity", "details": {"target": "minecraft:pig", "ticks": [0, 1, 4, 20]}}
        reads = {(probe["id"], "live", tick): {"pig": str(tick)} for tick in parity_items.TICKS}
        diffs = []
        with patch.object(parity_item_save.parity_summon_save, "verify_save") as verify:
            parity_item_save.verify_target(self.folder, probe, "java-ref", reads, diffs)
            verify.assert_called_once_with(self.folder, [probe | {"entry": "minecraft:pig"}], "java-ref",
                                           {(probe["id"], "live", 20): "20"}, diffs)
        self.assertEqual(probe["entry"], "minecraft:glass_bottle")

    def test_matching_final_inventory(self):
        self.save([STACK])
        self.verify()

    def test_empty_inventory(self):
        self.save([])
        with self.assertRaises(ValueError):
            self.verify()
        self.reads[self.probe["id"], "live", parity_items.TICKS[-1]]["inventory"] = "Probe has the following entity data: []"
        self.verify()
        raw = gzip.decompress(self.path.read_bytes())
        for element in (3, 10):
            self.path.write_bytes(gzip.compress(raw.replace(b"Inventory\x00", b"Inventory" + bytes([element]))))
            with self.assertRaisesRegex(ValueError, "invalid saved inventory"):
                self.verify()

    def test_wrong_version_or_tag_type(self):
        for version in (5140, "5141"):
            self.save([STACK], version=version)
            with self.assertRaisesRegex(ValueError, "DataVersion"):
                self.verify()

    def test_missing_save_or_inventory(self):
        with self.assertRaises((OSError, ValueError)):
            self.verify()
        self.save(None)
        with self.assertRaises(ValueError):
            self.verify()

    def test_wrong_player(self):
        self.save([STACK], UUID(int=1))
        with self.assertRaises(ValueError):
            self.verify()

    def test_invalid_stacks(self):
        for inventory in ([STACK | {"count": 2}], [STACK, STACK],
                          [STACK | {"components": {"minecraft:damage": 2}}]):
            with self.subTest(inventory=inventory):
                self.save(inventory)
                with self.assertRaises(ValueError):
                    self.verify()
