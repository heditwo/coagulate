from pathlib import Path
import unittest
from unittest.mock import patch

from harness.diff import snbt
from harness.joinkit.wire import Tag
from harness.suite.saved import component_value, world_problem
from harness.suite.scenario import compile_case


def saved_tag(value):
    if isinstance(value, Tag):
        return value
    if isinstance(value, dict):
        return Tag("compound", {k: saved_tag(v) for k, v in value.items()})
    if isinstance(value, list):
        items = [saved_tag(v) for v in value]
        return Tag("list", items, items[0].type if items else "end")
    return Tag("string" if isinstance(value, str) else "int", value)


class SavedContainers(unittest.TestCase):
    def setUp(self):
        self.row = {"input": "data get block -1 64 5", "output": (
            '-1, 64, 5 has the following block data: {x:-1,y:64,z:5,id:"minecraft:chest",'
            'Items:[{count:1,Slot:0b,id:"minecraft:apple"}]}')}
        self.item = {"count": 1, "Slot": 0, "id": "minecraft:apple"}
        self.chest = {"x": -1, "y": 64, "z": 5, "id": "minecraft:chest", "Items": [self.item]}
        self.chunk = {"xPos": -1, "zPos": 0, "block_entities": [self.chest]}

    def check(self, chunk):
        chunks = {(0, 0): {"xPos": 0, "zPos": 0, "block_entities": []}}
        if chunk:
            chunks[-1, 0] = chunk
        with patch("harness.suite.saved.anvil.read_nbt_file", return_value={"Data": {"Time": 1}}), \
                patch("harness.suite.saved.anvil.read_chunks", return_value={k: saved_tag(v) for k, v in chunks.items()}):
            return world_problem(Path("world"), {"sink": self.row})

    def test_saved_and_live_inventory(self):
        self.assertIsNone(self.check(self.chunk))
        for change in ({"count": 2}, {"Slot": 1}, {"id": "minecraft:stone"}):
            self.chest["Items"] = [self.item | change]
            self.assertEqual(self.check(self.chunk), "saved_container.sink")
        self.chest["Items"] = []
        self.assertEqual(self.check(self.chunk), "saved_container.sink")

    def test_missing_region_or_wrong_position(self):
        for chunk in (None, self.chunk | {"xPos": 0}, self.chunk | {"block_entities": []},
                      self.chunk | {"block_entities": [self.chest, self.chest]},
                      self.chunk | {"block_entities": [self.chest | {"z": 4}]}):
            self.assertEqual(self.check(chunk), "saved_container.sink")

    def test_missing_live_data(self):
        self.row["output"] = "There is no block entity at this position"
        self.assertEqual(self.check(self.chunk), "saved_container.sink")

    def test_typed_component_values(self):
        def parsed(text):
            return component_value(snbt.parse(text))

        for left, right in (("1b", "1"), ("1s", "1L"), ("1.0f", "1.0d"), ("0.0f", "-0.0f"),
                            ('"1"', "1"), ("[I;1]", "[1]"), ("[B;1B]", "[L;1L]"),
                            ("{a:[1,2]}", "{a:[2,1]}")):
            with self.subTest(left=left, right=right):
                self.assertNotEqual(parsed(left), parsed(right))
        self.assertEqual(parsed("{x:0.1f,y:1b}"), parsed("{y:1B,x:0.10000000149011612F}"))

    def test_saved_array_type_float_width_and_list_order(self):
        self.row["output"] = self.row["output"].replace("Slot:0b", (
            'Slot:0b,components:{"minecraft:custom_data":{raw:[B;-1B,2B],f:0.1f,seq:[3,2,1]}}'))
        data = {"seq": [3, 2, 1], "raw": Tag("byte_array", [-1, 2]), "f": Tag("float", 0.10000000149011612)}
        self.item["components"] = {"minecraft:custom_data": data}
        self.assertIsNone(self.check(self.chunk))
        for change in ({"raw": Tag("int_array", [-1, 2])}, {"raw": [-1, 2]}, {"seq": [1, 2, 3]},
                       {"f": Tag("double", 0.10000000149011612)}):
            self.item["components"] = {"minecraft:custom_data": data | change}
            self.assertEqual(self.check(self.chunk), "saved_container.sink")

    def test_duplicate_slot_or_extra_component(self):
        self.chest["Items"].append(self.item)
        self.assertEqual(self.check(self.chunk), "saved_container.sink")
        self.chest["Items"] = [self.item | {"components": {"minecraft:custom_data": {}}}]
        self.assertEqual(self.check(self.chunk), "saved_container.sink")

    def test_query_and_save_required(self):
        case = {"observe": {"sink": self.row["input"]}, "ticks": 1, "saved_containers": ["sink"],
                "finish": [{"save": True}]}
        for change in ({"finish": []}, {"finish": ["setblock -1 64 5 air", {"save": True}]},
                       {"saved_containers": ["unknown"]}, {"observe": {"sink": self.row["input"] + " Items"}}):
            with self.assertRaisesRegex(ValueError, "saved_containers"):
                compile_case("review", "save", case | change)
