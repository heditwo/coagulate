import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from . import data_map, matrix, parity_map, recipe_map, world_map


class DataMap(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        for key in ("DATA", "SOURCE"):
            context = patch.object(data_map, key, self.root)
            context.start()
            self.addCleanup(context.stop)

    def test_packs_require_every_flag_and_matching_metadata(self):
        folder = self.root / "world/flag"
        folder.mkdir(parents=True)
        (folder / "FeatureFlags.java").write_text('builder.createVanilla("vanilla");builder.createVanilla("test");')
        root = self.root / "datapacks"
        root.mkdir()
        with self.assertRaises(ValueError):
            list(world_map.packs())
        path = root / "test/pack.mcmeta"
        path.parent.mkdir()
        path.write_text('{"features":{"enabled":["minecraft:wrong"]}}')
        with self.assertRaises(ValueError):
            list(world_map.packs())
        path.write_text('{"features":{"enabled":["minecraft:test"]}}')
        with patch.object(data_map, "pack_format", return_value=[129, 0]):
            rows = list(parity_map.world_probes("packs", {}, ("restart",)))
        self.assertEqual([r["details"]["enabled"] for r in rows[:2]], [["vanilla"], ["vanilla", "test"]])
        self.assertEqual(len({row["id"] for row in rows}), 8)
        self.assertTrue(all(r["details"]["restart"] for r in rows))

    def test_world_packs_include_bad_metadata_and_reverse_precedence(self):
        with patch.object(data_map, "pack_format", return_value=[129, 0]):
            packs = {key: details for key, _, details in world_map.directory_packs()}
        for name, major in (("current", 129), ("future", 130)):
            case = packs[name]
            self.assertEqual(case["enabled"], ["vanilla"])
            self.assertEqual(case["discovered"], ["file/" + name])
            meta = json.loads(case["files"][name + "/pack.mcmeta"])
            self.assertEqual(meta["pack"]["min_format"], [major, 0])
        self.assertEqual(packs["broken"]["discovered"], [])
        with self.assertRaises(json.JSONDecodeError):
            json.loads(packs["broken"]["files"]["broken/pack.mcmeta"])
        self.assertEqual(packs["alpha"]["files"], packs["beta"]["files"])
        for name in ("alpha", "beta"):
            case = packs[name]
            self.assertEqual(case["enabled"][-1], "file/" + name)
            self.assertEqual(case["source"], name)
            self.assertEqual(case["commands"][1], "function suite:source")

    def test_gametest_rotation_and_registry_inputs(self):
        registries = {"test_environment": ["default"], "test_instance": ["trial"], "test_function": ["ok"]}
        definition = {"type": "minecraft:function", "function": "minecraft:ok", "max_ticks": 1,
                      "setup_ticks": 1, "environment": "minecraft:default", "structure": "minecraft:empty"}
        tables = {"test_instance": {"minecraft:trial": definition},
                  "test_environment": {"minecraft:default": {"type": "minecraft:all_of", "definitions": []}}}
        variants = parity_map.GROUPS["gametests"]
        with patch.object(data_map, "definitions", side_effect=tables.__getitem__):
            rows = list(parity_map.gametest_probes(registries, variants))
            self.assertEqual([r["variant"] for r in rows], ["none", "clockwise_90", "180", "counterclockwise_90"])
            for turn, row in enumerate(rows):
                self.assertTrue(row["details"]["setup"][1].endswith(f"minecraft:trial 1 false {turn}"))
                self.assertEqual(row["details"]["ticks"], list(range(6)))
            for key in registries:
                with self.assertRaises(ValueError):
                    list(parity_map.gametest_probes(registries | {key: []}, variants))
            for functions in (["ok", "ok"], ["ok", "uncovered"]):
                with self.assertRaises(ValueError):
                    list(parity_map.gametest_probes(registries | {"test_function": functions}, variants))
            for field, value in (("structure", None), ("structure", "minecraft:other"),
                                 ("dimension", "minecraft:the_end"), ("rotation", "180"), ("required", 0)):
                with patch.dict(definition, {field: value}), self.assertRaises(ValueError):
                    list(parity_map.gametest_probes(registries, variants))
            for limit in (False, 0, -1, 10000):
                definition["max_ticks"] = limit
                with self.assertRaises(ValueError):
                    list(parity_map.gametest_probes(registries, variants))

    def test_world_presets_require_all_dimensions_and_known_generators(self):
        types = {"minecraft:overworld": {"coordinate_scale": 1, "min_y": -64, "height": 384}}
        worlds = {key: {"type": "minecraft:overworld", "generator": {"type": "minecraft:noise"}}
                  for key in world_map.DIMENSIONS}
        regs = {"dimension_type": ["overworld"], "worldgen/chunk_generator": ["noise", "flat", "debug"]}
        tables = {"dimension_type": types, "worldgen/world_preset": {"minecraft:normal": {"dimensions": worlds}}}
        with patch.object(data_map, "definitions", side_effect=lambda key: tables[key].items()):
            rows = list(parity_map.world_probes("dimensions", regs, ("generate", "reload")))
            self.assertEqual(len({r["id"] for r in rows}), 6)
            self.assertEqual(sum(r["details"]["restart"] for r in rows), 3)
            worlds["minecraft:the_end"]["generator"]["type"] = "minecraft:unknown"
            with self.assertRaises(ValueError):
                list(world_map.dimensions(regs))
            del worlds["minecraft:the_end"]
            with self.assertRaises(ValueError):
                list(world_map.dimensions(regs))

    def test_portal_windows_match_the_authored_cases(self):
        regs = {"block": ["nether_portal", "end_portal"]}
        rows = list(parity_map.world_probes("portals", regs, ("transfer",)))
        self.assertEqual({r["details"]["destination"]: r["details"]["ticks"] for r in rows},
                         {"minecraft:the_end": list(range(21)), "minecraft:the_nether": list(range(41))})
        with self.assertRaises(ValueError):
            list(world_map.portal_cases(["end_portal"]))
        with patch.object(world_map.scenario, "authored", return_value=[]), self.assertRaises(ValueError):
            list(world_map.portal_cases(regs["block"]))

    def test_recipe_grid_preserves_empty_rows_and_resolves_tags(self):
        recipe = {"type": "minecraft:crafting_shaped", "pattern": ["###", "   ", "###"],
                  "key": {"#": "#minecraft:logs"}}
        tags = {"#minecraft:logs": ["minecraft:oak_log"]}
        row = [{"id": "minecraft:oak_log"}] * 3
        self.assertEqual(recipe_map.inputs(recipe, {"minecraft:oak_log"}, tags), [row, [None] * 3, row])
        with self.assertRaises(ValueError):
            recipe_map.inputs(recipe, set(), tags)
        with self.assertRaises(ValueError):
            recipe_map.inputs(recipe, {"minecraft:oak_log"}, {})

    def test_transmutation_cannot_select_the_result_as_input(self):
        recipe = {"type": "minecraft:crafting_transmute", "input": "#colors",
                  "material": "blue_dye", "result": {"id": "blue"}}
        items = {"blue", "red", "blue_dye"}
        self.assertEqual(recipe_map.inputs(recipe, items, {"#colors": ["blue", "red"]}),
                         [[{"id": "red"}, {"id": "blue_dye"}]])
        with self.assertRaises(ValueError):
            recipe_map.inputs(recipe, items, {"#colors": ["blue"]})

    def test_decorated_pot_uses_a_sherd_to_distinguish_the_basic_recipe(self):
        recipe = {key: "#pots" for key in ("back", "left", "right", "front")}
        recipe["type"] = "minecraft:crafting_decorated_pot"
        choices = ["minecraft:brick", "minecraft:angler_pottery_sherd"]
        grid = recipe_map.inputs(recipe, choices, {"#pots": choices})
        self.assertEqual(grid[0][1]["id"], choices[1])
        with self.assertRaises(ValueError):
            recipe_map.inputs(recipe, choices, {"#pots": choices[:1]})

    def test_display_mapping_requires_a_unique_inverse(self):
        names = ["special", "simple"]
        for starts, ids, owners in (([0, 0, 1], [0], [1]), ([0, 0, 1], [0], [0]),
                                    ([0, 1, 2], [0, 0], [0, 1]), ([0, 0, 2], [0], [1])):
            with patch.object(matrix, "generated_tables", return_value=(names, starts, ids, owners)):
                if owners == [1] and starts[-1] == 1:
                    self.assertEqual(dict(recipe_map.recipe_displays()), {"special": [], "simple": [0]})
                else:
                    with self.assertRaises(ValueError):
                        list(recipe_map.recipe_displays())

    def test_brewing_needs_a_start_tick_and_fuel(self):
        recipe = {"type": "minecraft:brewing", "input": {"item": "potion", "potion_contents": {"potions": "water"}},
                  "reagent": {"item": "wart"}}
        grid = recipe_map.inputs(recipe, {"potion", "wart"}, {})
        self.assertEqual(grid[0][0]["components"]["minecraft:potion_contents"], {"potion": "water"})
        with patch.object(recipe_map, "recipes", return_value=[("minecraft:test", "Brew", "brewing_stand", recipe, grid, [])]):
            row, = parity_map.recipe_probes({}, recipe_map.VARIANTS)
            self.assertEqual(row["details"]["ticks"], [0, 1, 400, 401])
            self.assertEqual(row["details"]["fuel"], "minecraft:blaze_powder")

    def test_generated_chunks_must_be_complete_and_ordered(self):
        first = 'const TEXT_0: [u8; 1] = b"a"'
        second = 'const TEXT_1: [u8; 1] = b"b"'
        self.assertEqual(data_map.pack_bytes(first + "\n" + second), b"ab")
        for source in (second, first + "\n" + first, first.replace("u8; 1", "u8; 2")):
            with self.assertRaises(ValueError):
                data_map.pack_bytes(source)

    def test_loot_roster_includes_empty_rolls(self):
        folder = self.root / "loot_table/blocks"
        folder.mkdir(parents=True)
        path = folder / "air.json"
        entries = [("minecraft:blocks/air", b'{"type":"minecraft:block"}')]
        with patch.object(data_map, "generated_entries", return_value=entries):
            with self.assertRaises(ValueError):
                list(parity_map.loot_probes())
            path.write_text('{"type":"minecraft:block"}')
            row, = parity_map.loot_probes()
            self.assertEqual(row["details"]["loot_seed"], parity_map.SEED)
            self.assertEqual(row["details"]["context"], "minecraft:block")
            path.write_text('{"type":"minecraft:chest"}')
            with self.assertRaisesRegex(ValueError, "Stale loot_table"):
                list(parity_map.loot_probes())
            for invalid in ('{"pools":[]}', '{"type":"minecraft:block","type":"minecraft:chest"}'):
                path.write_text(invalid)
                with self.assertRaises(ValueError):
                    list(parity_map.loot_probes())

    def test_trigger_roster_keeps_unreferenced_and_impossible(self):
        folder = self.root / "advancements/triggers"
        folder.mkdir(parents=True)
        types = ["impossible", "example", "voluntary_exile"]
        (folder / "CriteriaTriggers.java").write_text(
            "\n".join(f'register("{name}", new TestTrigger());' for name in types))
        path = self.root / "advancement/test.json"
        path.parent.mkdir()
        criteria = {"a": {"trigger": "minecraft:impossible"}, "b": {"trigger": "minecraft:example"},
                    "c": {"trigger": "minecraft:example", "conditions": {"value": 1}}}
        path.write_text(json.dumps({"criteria": criteria}))
        entries = [("minecraft:test", json.dumps({"criteria": criteria}, separators=(",", ":")).encode())]
        with patch.object(data_map, "generated_entries", return_value=entries):
            variants = parity_map.GROUPS["advancements"]
            version = self.root / "pkg/vanilla/version_data.blood"
            version.parent.mkdir(parents=True)
            version.write_text("pub const DATA_PACK_FORMAT_MAJOR: u32 = 129\npub const DATA_PACK_FORMAT_MINOR: u32 = 0\n")
            with patch.object(matrix, "HARNESS", self.root / "harness"):
                rows = list(parity_map.advancement_probes(types, variants))
                version.write_text("")
                with self.assertRaises(ValueError):
                    data_map.trigger_pack("unused")
                with self.assertRaises(ValueError):
                    data_map.trigger_pack("../invalid")
            self.assertEqual(len({r["id"] for r in rows}), 4)
            self.assertEqual([r["variant"] for r in rows], ["impossible", "criterion", "criterion", "trigger"])
            self.assertFalse(rows[0]["details"]["award"])
            self.assertEqual(rows[2]["details"]["criterion"]["conditions"], {"value": 1})
            details = rows[3]["details"]
            self.assertEqual(details["criterion"]["advancement"], "suite:voluntary_exile")
            self.assertEqual(details["ticks"], [0, 1, 599, 600, 601, 602])
            self.assertEqual(details["preset"], "minecraft:normal")
            self.assertEqual(details["pack"]["pack.mcmeta"]["pack"]["max_format"], [129, 0])
            self.assertEqual(details["pack"]["data/suite/advancement/voluntary_exile.json"]["criteria"],
                             {"probe": {"trigger": "minecraft:voluntary_exile"}})
            self.assertTrue(all("pack" not in row["details"] for row in rows[:3]))
            with self.assertRaises(ValueError):
                list(data_map.trigger_cases(types[:-1]))
            path.write_text('{"criteria":{"d":{"trigger":"minecraft:unknown"}}}')
            entries[0] = ("minecraft:test", path.read_bytes())
            with self.assertRaisesRegex(ValueError, "Unregistered trigger"):
                list(data_map.trigger_cases(types))
