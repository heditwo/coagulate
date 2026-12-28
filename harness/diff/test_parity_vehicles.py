"""Controls for the saved boat and raft checks."""

import unittest
from pathlib import Path
from unittest.mock import patch

from harness.diff import canon, parity_summon_save, snbt
from harness.joinkit.wire import Tag
from harness.suite.saved import component_value


class VehicleTest(unittest.TestCase):
    def setUp(self):
        self.live = snbt.parse('{UUID:[I;1,2,3,4],Tags:["parity_1"],Pos:[-0.5d,65d,32d]}')

    def disk_entity(self, data):
        fields = component_value(data).value
        fields["Pos"] = Tag("list", [Tag("double", float(v[:-1])) for v in data["Pos"]], "double")
        return Tag("compound", fields)

    def check(self, kind, live, saved):
        entry = "minecraft:" + kind
        data = self.live | snbt.parse(live)
        disk = self.disk_entity(self.live | snbt.parse(saved)).value
        disk["id"] = Tag("string", entry)
        parity_summon_save.check_entity({"entry": entry}, data, [((-1, 2), True, disk)])

    def test_plain_and_empty(self):
        for kind in ("acacia_boat", "bamboo_raft"):
            self.check(kind, "{}", "{}")
            with self.assertRaises(ValueError):
                self.check(kind, "{}", "{Items:[]}")
        for kind in ("acacia_chest_boat", "bamboo_chest_raft"):
            self.check(kind, "{Items:[]}", "{Items:[]}")
            for bad in ("{}", "{Items:0}", "{Items:[],LootTableSeed:73L}"):
                with self.assertRaises(ValueError):
                    self.check(kind, "{Items:[]}", bad)

    def test_components_and_unopened_loot(self):
        items = ('{Items:[{Slot:0b,id:"minecraft:apple",count:3},'
                 '{Slot:26b,id:"minecraft:stick",count:1,components:{"minecraft:custom_data":{x:4b}}}]}')
        for kind in ("acacia_chest_boat", "bamboo_chest_raft"):
            self.check(kind, items, items)
            for change in ("26b", "4b"):
                with self.assertRaises(ValueError):
                    self.check(kind, items, items.replace(change, change[:-1]))
            for seed in ("", ",LootTableSeed:73L"):
                loot = '{LootTable:"minecraft:chests/simple_dungeon"' + seed + '}'
                self.check(kind, loot, loot)
                with self.assertRaises(ValueError):
                    self.check(kind, loot, "{Items:[]}")
                with self.assertRaises(ValueError):
                    self.check(kind, loot, '{LootTable:"minecraft:chests/simple_dungeon",LootTableSeed:1L}')

    def test_identity_is_unique_and_matches(self):
        probe = {"entry": "minecraft:acacia_boat"}
        entity = self.disk_entity(self.live).value | {"id": Tag("string", probe["entry"])}
        for entities in ([], [entity, entity], [entity | {"id": Tag("string", "minecraft:bamboo_raft")}],
                         [entity | {"Tags": Tag("list", [], "end")}],
                         [entity | {"UUID": Tag("int_array", [4, 3, 2, 1])}]):
            with self.assertRaises(ValueError):
                parity_summon_save.check_entity(probe, self.live, [((-1, 2), True, e) for e in entities])

    def test_entity_region_must_identify_its_chunk(self):
        entity = self.disk_entity(self.live)
        chunk = Tag("compound", {"DataVersion": Tag("int", 5141), "Position": Tag("int_array", [-1, 2]),
                                 "Entities": Tag("list", [entity], "compound")})
        self.assertEqual(list(parity_summon_save.saved_entities({(-1, 2): chunk})), [((-1, 2), True, entity.value)])
        with self.assertRaises(ValueError):
            list(parity_summon_save.saved_entities({(0, 2): chunk}))
        for version in (None, Tag("int", 5140), Tag("long", 5141)):
            with patch.dict(chunk.value, DataVersion=version), self.assertRaisesRegex(ValueError, "version"):
                list(parity_summon_save.saved_entities({(-1, 2): chunk}))

    def test_summon_save_follows_the_serialization_flag_and_last_read(self):
        probe = {"id": "summon", "entry": "minecraft:pig", "details": {"ticks": [0, 20]}}
        row = {"name": probe["entry"], "can_summon": True, "can_serialize": True}
        live = self.live | snbt.parse('{Items:[],Health:20.0f}')
        pig = self.disk_entity(live | {"id": '"minecraft:pig"'})
        pig.value["Health"] = Tag("float", 20.0)
        chunk = Tag("compound", {"DataVersion": Tag("int", 5141), "Position": Tag("int_array", [-1, 2]),
                                 "Entities": Tag("list", [pig], "compound")})
        label = "Pig" + canon.ENTITY_DATA
        reads = {("summon", "live", 0): label + "{}",
                 ("summon", "live", 20): label + snbt.canonical(live)}
        chunks = {(-1, 2): chunk}

        def verify():
            diffs = []
            parity_summon_save.verify_save(Path("."), [probe], "java-ref", reads, diffs)
            return diffs

        with (patch.object(parity_summon_save.matrix, "extract_json", return_value=[row]),
              patch.object(parity_summon_save.anvil, "read_chunks", return_value=chunks)):
            self.assertEqual(verify(), [])
            with patch.dict(pig.value, Health=Tag("double", 20.0)):
                diff, = verify()
                self.assertEqual((diff["probe_id"], diff["tick"], diff["server"]), ("summon", 20, "java-ref"))
            with patch.dict(chunks, clear=True):
                self.assertIn("found 0", verify()[0]["detail"])
            with patch.dict(row, can_serialize=False):
                self.assertIn("non-serializable", verify()[0]["detail"])
                with patch.dict(chunks, clear=True):
                    self.assertEqual(verify(), [])
            with patch.dict(row, can_serialize=1), self.assertRaisesRegex(ValueError, "serialization flag"):
                verify()

    def test_vehicle_must_be_the_only_uuid_and_a_root_in_its_live_chunk(self):
        probe = {"entry": "minecraft:acacia_chest_boat"}
        live = self.live | snbt.parse('{Items:[{Slot:26b,id:"minecraft:stone",count:2}]}')
        boat = self.disk_entity(live | {"id": '"minecraft:acacia_chest_boat"'})

        def chunk(coord, *entities):
            return Tag("compound", {"DataVersion": Tag("int", 5141), "Position": Tag("int_array", list(coord)),
                                    "Entities": Tag("list", list(entities), "compound")})

        def riding(passenger):
            return Tag("compound", {"id": Tag("string", "minecraft:pig"),
                                    "Passengers": Tag("list", [passenger], "compound")})

        def check(chunks):
            parity_summon_save.check_entity(probe, live, parity_summon_save.saved_entities(chunks))

        home, other = (-1, 2), (0, 0)
        check({home: chunk(home, boat)})
        unrelated = Tag("compound", boat.value | {"UUID": Tag("int_array", [5, 6, 7, 8])})
        check({home: chunk(home, boat, riding(unrelated))})
        with self.assertRaisesRegex(ValueError, "found 2"):
            check({home: chunk(home, boat, riding(boat))})
        for duplicate in (boat, riding(boat), riding(riding(boat))):
            with self.assertRaisesRegex(ValueError, "found 2"):
                check({home: chunk(home, boat), other: chunk(other, duplicate)})
        with self.assertRaisesRegex(ValueError, "passenger"):
            check({home: chunk(home, riding(boat))})
        with self.assertRaisesRegex(ValueError, "expected .*2"):
            check({other: chunk(other, boat)})
