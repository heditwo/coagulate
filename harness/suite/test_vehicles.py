import unittest
from copy import deepcopy
from unittest.mock import patch

from harness.joinkit.wire import Tag
from . import vehicles
from .saved import component_value, reload_plan
from .scenario import compile_case


class VehicleEvidence(unittest.TestCase):
    def setUp(self):
        self.rows = {}
        self.entities = {}
        labels = {}
        stub = patch.object(vehicles, "restart_labels", return_value=labels)
        stub.start()
        self.addCleanup(stub.stop)
        for tag, entity, command, data in vehicles.vehicles():
            labels[entity] = entity
            body = command.partition("{")[2]
            x, _, z = command.split()[2:5]
            self.rows[tag] = {"input": f"data get entity @e[tag={tag},limit=1]",
                              "output": f"{entity} has the following entity data: {{Pos:[{x}d,65.0d,{z}d],"
                                        "Motion:[0d,0d,0d],Rotation:[0f,0f]," + body}
            self.entities[tag] = component_value(data | {"id": f'"{entity}"'})
            for key, kind, values in (("Pos", "double", [float(x), 65., float(z)]),
                                      ("Motion", "double", [0.] * 3), ("Rotation", "float", [0.] * 2)):
                self.entities[tag].value[key] = Tag("list", [Tag(kind, n) for n in values], kind)

    def saved(self, other=None):
        chunk = Tag("compound", {"Entities": Tag("list", list(self.entities.values()), "compound"),
                                 "Position": Tag("int_array", [0, 0])})
        chunks = {(0, 0): chunk}
        if other is not None:
            chunks[1, 0] = Tag("compound", {"Entities": Tag("list", [other], "compound"),
                                             "Position": Tag("int_array", [1, 0])})
        with patch.object(vehicles.anvil, "read_chunks", return_value=chunks):
            return vehicles.saved_problem("world", self.rows)

    def test_restart_plan_keeps_all_controls(self):
        case = vehicles.case()
        probe = reload_plan(compile_case("entities", vehicles.NAME, case))
        self.assertEqual(len(probe["steps"]), 12)
        self.assertEqual([step["rcon"] for step in probe["steps"][2:]], list(case["observe"].values()))
        case["saved_containers"].pop()
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            compile_case("entities", vehicles.NAME, case)

    def test_saved_stacks_plain_controls_and_loot(self):
        self.assertIsNone(self.saved())
        for family in ("boat", "raft"):
            for suffix, field in (("cargo", "Items"), ("empty", "Items"), ("loot", "LootTable"),
                                  ("seeded", "LootTableSeed"), ("plain", "UUID")):
                tag = f"{family}_{suffix}"
                with self.subTest(tag=tag), patch.dict(self.entities[tag].value):
                    del self.entities[tag].value[field]
                    self.assertEqual(self.saved(), "saved_vehicle." + tag)
            with patch.dict(self.entities[family + "_plain"].value, Items=Tag("list", [], "end")):
                self.assertEqual(self.saved(), "saved_vehicle." + family + "_plain")
        with patch.dict(self.entities, duplicate=self.entities["boat_empty"]):
            self.assertEqual(self.saved(), "saved_vehicle.boat_empty")

    def test_vehicle_uuid_must_be_unique_across_roots_and_nested_passengers(self):
        def carrier(passenger):
            return Tag("compound", {"id": Tag("string", "minecraft:pig"),
                                    "Passengers": Tag("list", [passenger], "compound")})

        duplicate = deepcopy(self.entities["boat_cargo"])
        with patch.dict(self.entities, pig=carrier(duplicate)):
            self.assertEqual(self.saved(), "saved_vehicle.boat_cargo")
        self.assertEqual(self.saved(carrier(carrier(duplicate))), "saved_vehicle.boat_cargo")
        with patch.dict(self.entities):
            del self.entities["boat_cargo"]
            self.assertEqual(self.saved(duplicate), "saved_vehicle.boat_cargo")
            self.entities["pig"] = carrier(duplicate)
            self.assertEqual(self.saved(), "saved_vehicle.boat_cargo")
        duplicate.value["UUID"] = Tag("int_array", [1, 2, 3, 4])
        self.assertIsNone(self.saved(carrier(duplicate)))

    def test_live_and_reloaded_labels_must_match_the_vehicle_type(self):
        for tag, row in self.rows.items():
            altered = "Pig has the following entity data: " + row["output"].partition(" has the following entity data: ")[2]
            with self.subTest(tag=tag), patch.dict(row, output=altered), self.assertRaisesRegex(ValueError, "label"):
                self.saved()

    def test_live_or_reloaded_inventory_must_preserve_types_and_slots(self):
        for tag, old, new in (("raft_cargo", "26b", "25b"), ("boat_cargo", "probe:1b", "probe:1"),
                              ("raft_cargo", "[I;2,3]", "[L;2L,3L]"), ("raft_empty", ",Items:[]", ""),
                              ("boat_seeded", "73L", "74L"), ("boat_plain", "40,50", "41,50")):
            row = self.rows[tag]
            with self.subTest(tag=tag), self.assertRaises(ValueError):
                vehicles.reading(tag, row | {"output": row["output"].replace(old, new)})
