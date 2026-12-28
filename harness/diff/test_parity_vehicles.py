"""Controls for the saved boat and raft checks."""

import unittest

from harness.diff import parity_vehicles, snbt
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
        parity_vehicles.check_vehicle({"entry": entry}, data, [((-1, 2), True, disk)])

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
                parity_vehicles.check_vehicle(probe, self.live, [((-1, 2), True, e) for e in entities])

    def test_entity_region_must_identify_its_chunk(self):
        entity = self.disk_entity(self.live)
        chunk = Tag("compound", {"Position": Tag("int_array", [-1, 2]),
                                 "Entities": Tag("list", [entity], "compound")})
        self.assertEqual(list(parity_vehicles.saved_entities({(-1, 2): chunk})), [((-1, 2), True, entity.value)])
        with self.assertRaises(ValueError):
            list(parity_vehicles.saved_entities({(0, 2): chunk}))

    def test_vehicle_must_be_the_only_uuid_and_a_root_in_its_live_chunk(self):
        probe = {"entry": "minecraft:acacia_chest_boat"}
        live = self.live | snbt.parse('{Items:[{Slot:26b,id:"minecraft:stone",count:2}]}')
        boat = self.disk_entity(live | {"id": '"minecraft:acacia_chest_boat"'})

        def chunk(coord, *entities):
            return Tag("compound", {"Position": Tag("int_array", list(coord)),
                                    "Entities": Tag("list", list(entities), "compound")})

        def riding(passenger):
            return Tag("compound", {"id": Tag("string", "minecraft:pig"),
                                    "Passengers": Tag("list", [passenger], "compound")})

        def check(chunks):
            parity_vehicles.check_vehicle(probe, live, parity_vehicles.saved_entities(chunks))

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
