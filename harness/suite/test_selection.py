from argparse import Namespace
import unittest
from unittest.mock import patch

from harness.suite import __main__ as suite, matrix
from harness.suite.scenario import compile_case


class SelectedCases(unittest.TestCase):
    def test_experimental_profile_requires_explicit_selection_before_sharding(self):
        cases = [("review", "first", {}), ("review", "experiment", {"profile": "flat-redstone"}),
                 ("review", "second", {"profile": "flat-online"}), ("review", "third", {"profile": "flat"})]
        args = Namespace(tier="fast", area=None, match="*", real_client=False, shards=2, shard=0)
        with patch.object(suite, "authored", return_value=cases), patch.object(suite, "generated", return_value=[]):
            self.assertEqual(list(suite.cases(args)), [cases[0], cases[3]])
            args.shard = 1
            self.assertEqual(list(suite.cases(args)), [cases[2]])
            args.shards, args.shard = 1, 0
            args.match = "experiment"
            self.assertEqual(list(suite.cases(args)), [])
            args.match = "*"
            args.profile = "flat-redstone"
            self.assertEqual(list(suite.cases(args)), [cases[1]])
            args.profile = "flat"
            self.assertEqual(list(suite.cases(args)), [cases[0], cases[3]])

    def test_air_uses_an_empty_slot(self):
        for item, action in (("stone", {"hold": ["Probe", "minecraft:stone", 0]}),
                             ("air", {"slot": ["Probe", 0]})):
            case = matrix.use(item, "redstone_lamp")
            self.assertEqual(case["setup"][-2:], [action, {"check_hand": True}])
            steps = compile_case("gameplay", "use", case)["steps"]
            self.assertIn({"rcon": "data get entity Probe Inventory", "note": [0, "check_hand"]}, steps)
            case["setup"].pop(-2)
            with self.assertRaisesRegex(ValueError, "check_hand"):
                compile_case("gameplay", "use", case)
        for previous, flag in ((["Probe", 9], True), (["Probe", False], True),
                               (["Probe", 0], 1), (["Probe"], True), (["P @a", 1], True)):
            case["setup"] = [{"slot": previous}, {"check_hand": flag}]
            with self.assertRaisesRegex(ValueError, "check_hand"):
                compile_case("gameplay", "use", case)

    def test_generated_targets_are_checked_before_actions(self):
        block = "minecraft:oak_stairs[facing=north]"
        for spec in (matrix.neighbour(block, "6 64 5", strict=True), matrix.use("stone", block)):
            self.assertIn(f"execute if block 5 64 5 {block}", spec["setup"])
        case = matrix.pathing("zombie", "minecraft:oak_door[half=lower]", raw=True)
        placed = [cmd for cmd in case["setup"] if cmd.startswith("setblock ")]
        checks = [cmd for cmd in case["setup"] if cmd.startswith("execute if block ")]
        self.assertEqual(len(placed), 12)
        self.assertEqual(checks, [cmd.replace("setblock ", "execute if block ").removesuffix(" strict")
                                  for cmd in placed])
        self.assertLess(case["setup"].index(placed[-1]), case["setup"].index(checks[0]))

    def test_block_report_requires_every_state_in_registry_order(self):
        tables = ([0, 2, 3], [1, 0], [0, 1, 1], [0], ["lit"], [0, 2], ["true", "false"])
        on = {"id": 0, "properties": {"lit": "true"}}
        off = {"id": 1, "properties": {"lit": "false"}, "default": True}
        air = {"id": 2, "default": True}
        report = {"lamp": {"states": [on, off]}, "air": {"states": [air]}}
        blocks = ["lamp", "air"]
        with patch.object(matrix, "generated_tables", return_value=tables):
            matrix.check_state_report(report, blocks, 3)
            for states in ([on], [on, off, off], [on, on], [off, on], [on | {"id": False}, off],
                           [on, off | {"id": -1}], [on, off | {"default": 1}],
                           [on | {"properties": off["properties"]}, off]):
                with self.subTest(states=states), self.assertRaises(ValueError):
                    matrix.check_state_report(report | {"lamp": {"states": states}}, blocks, 3)
            for registry, count in ((["air"], 3), (blocks[::-1], 3), (blocks, 4), (blocks + ["air"], 3)):
                with self.assertRaises(ValueError):
                    matrix.check_state_report(report, registry, count)

    def test_block_masks_need_exact_width_and_values(self):
        state = {"pathfindable": [True, False, True], "heightmap_opaque": [False] * 5 + [True]}
        with patch.object(matrix, "generated_tables", return_value=([5], [32])):
            matrix.check_block_masks([state], [0])
            for key in state:
                bits = state[key]
                for bad in (bits[:-1], bits + [False], [not bits[0], *bits[1:]], [int(bits[0]), *bits[1:]]):
                    with self.assertRaisesRegex(ValueError, key):
                        matrix.check_block_masks([state | {key: bad}], [0])

    def test_authored_areas_do_not_load_unrelated_registry_data(self):
        with patch.object(matrix, "registries", side_effect=FileNotFoundError):
            for area in ("worldgen", "review", "redstone", "client"):
                args = Namespace(tier="nightly", area=area, match="*", restart=False,
                                 real_client=area == "client", shards=1, shard=0)
                selected = list(suite.cases(args))
                self.assertTrue(selected)
                self.assertEqual({case[0] for case in selected}, {area})
            for area in (None, "entities", "blocks", "gameplay"):
                with self.assertRaises(FileNotFoundError):
                    list(matrix.generated("nightly", area))

    def test_fast_selection_needs_no_registry_data(self):
        with patch.object(matrix, "registries", side_effect=FileNotFoundError):
            self.assertEqual(list(matrix.generated("fast", "blocks")), [])
            self.assertEqual(list(matrix.generated("fast", "entities")), list(matrix.generated("fast")))
            self.assertEqual(len(list(matrix.generated("fast"))), 1)
