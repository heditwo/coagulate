import unittest
from unittest.mock import patch

from harness.diff import snbt
from . import block_entity_map, matrix, parity_map


class ParityMap(unittest.TestCase):
    def test_debug_order_and_separate_pad_variants(self):
        data = {"states": [{}] * 7, "blocks": [{"name": "minecraft:lamp", "class": "Lamp"}]}
        report = {"minecraft:lamp": {"states": [{"id": i, "properties": {"n": str(i)}} for i in range(7)]}}
        with patch.object(matrix, "block_inputs", return_value=(data, report)):
            rows = list(parity_map.block_probes(["lamp"], parity_map.BLOCK_VARIANTS))
            with self.assertRaises(ValueError):
                list(parity_map.block_probes(["wrong"], ("placement",)))
        self.assertEqual(len(rows), 42)
        self.assertEqual(len({row["id"] for row in rows}), 42)
        self.assertEqual(len({(row["variant"], *row["pos"]) for row in rows}), 42)
        debug = [row for row in rows if row["variant"] == "debug"]
        self.assertEqual([row["pos"] for row in debug],
                         [[1, 70, 1], [1, 70, 3], [1, 70, 5], [3, 70, 1], [3, 70, 3], [3, 70, 5], [5, 70, 1]])
        self.assertEqual(rows[-1]["details"]["state"], "minecraft:lamp[n=6]")
        self.assertEqual(rows[-1]["details"]["ticks"], [0, 1, 4, 20])
        self.assertEqual(debug[-1]["details"]["ticks"], [0])
        for row in rows:
            timed = row["variant"] in ("update", "gravity", "water", "random_tick")
            self.assertIs(row["details"]["client"], timed)
            self.assertEqual(row["details"]["ticks"], [0, 1, 4, 20] if timed else [0])

    def test_entity_client_cases_and_class_mapping(self):
        names = ["item", "player", "fishing_bobber"]
        data = [{"name": "minecraft:" + name, "can_summon": name == "item"} for name in names]
        tables = (["Player", "FishingHook", "ItemEntity"], [2, 0, 1])
        with patch.object(matrix, "extract_json", return_value=data), patch.object(parity_map, "check_summons"), \
                patch.object(matrix, "generated_tables", return_value=tables):
            rows = list(parity_map.entity_probes(names, parity_map.ENTITY_VARIANTS))
            self.assertEqual([row["class"] for row in rows], ["ItemEntity", "Player", "FishingHook"])
            self.assertEqual([row["variant"] for row in rows], ["summon", "player", "fishing_bobber"])
            self.assertEqual(len({tuple(row["pos"]) for row in rows}), 3)
            self.assertEqual(list(parity_map.entity_probes(names, ("summon",))), rows[:1])
            self.assertIn("parity_0", rows[0]["details"]["nbt"])
            self.assertIn("minecraft:apple", rows[0]["details"]["nbt"])
            for row in rows[1:]:
                self.assertTrue(row["details"]["client"])
                self.assertIsNone(row["details"]["nbt"])
            with self.assertRaises(ValueError):
                list(parity_map.entity_probes(names[::-1], ("summon",)))
            data[0]["can_summon"] = False
            with self.assertRaises(ValueError):
                list(parity_map.entity_probes(names, ("summon",)))

    def test_capture_labels_are_bound_to_their_own_translation_key(self):
        keys = ["entity.minecraft.pig", "entity.minecraft.boat", "entity.minecraft.falling_block_type",
                "block.minecraft.sand", "block.minecraft.air"]
        source = 'const TEXT: [str; 5] = [\n    "Pig",\n    "Boat",\n    "Falling %s",\n    "Sand",\n    "Air",\n]\n'
        with patch.object(matrix, "generated_tables", return_value=(keys,)), patch.object(matrix, "HARNESS") as root:
            root.parent.__truediv__.return_value.read_text.return_value = source
            parity_map.check_entity_labels({"minecraft:boat": "Boat", "minecraft:falling_block": "Falling Sand",
                                            "minecraft:item": "Air"})
            for name in ("minecraft:pig", "minecraft:missing", "minecraft:falling_block", "minecraft:item"):
                with self.assertRaises(ValueError):
                    parity_map.check_entity_labels({name: "Boat"})

    @patch.object(parity_map, "check_entity_labels", new=lambda labels: None)
    def test_summon_captures_cover_only_summonable_types(self):
        data = [{"name": "minecraft:item", "can_summon": True}, {"name": "minecraft:player", "can_summon": False}]
        item = {"name": "minecraft:item", "text": "Item has the following entity data: {}", "varying": []}
        with patch.object(matrix, "extract_json") as extract, patch.object(matrix, "HARNESS"), \
                patch.object(matrix, "generated_tables", return_value=([0, 0, 0],)), patch.object(matrix, "check_captures") as check:
            extract.return_value = {"entities": [item]}
            parity_map.check_summons(data)
            self.assertEqual(check.call_args.args[2], [{"text": "{}", "varying": []}, {}])
            for rows in ([], [item, item], [item | {"name": "minecraft:player"}], [item | {"text": "{}"}]):
                extract.return_value = {"entities": rows}
                with self.assertRaises(ValueError):
                    parity_map.check_summons(data)

    def test_block_entity_text_and_varying_fields_must_match_the_same_capture(self):
        source = ('const DEFAULT_NBT: [str; 2] = [\n    "{}",\n    "",\n]\n'
                  'const DEFAULT_NBT_VARYING: [str; 1] = [\n    "time",\n]\n')
        rows = [{"text": "{}", "varying": ["time"]}, {}]
        matrix.check_captures("DEFAULT_NBT", "DEFAULT_NBT_VARYING", rows, source, [0, 1, 1])
        for change in ({"text": "{stale:1}"}, {"varying": ["other"]}, {"varying": "time"}):
            with patch.dict(rows[0], change), self.assertRaises(ValueError):
                matrix.check_captures("DEFAULT_NBT", "DEFAULT_NBT_VARYING", rows, source, [0, 1, 1])
        with self.assertRaises(ValueError):
            matrix.check_captures("DEFAULT_NBT", "DEFAULT_NBT_VARYING", rows, source, [0, 0, 1])

    def test_one_tick_capture_has_a_separate_identity_and_varying_fields(self):
        row = {"type": "minecraft:vault", "text": "{}", "varying": [],
               "one_tick_text": '{id:"minecraft:vault",server_data:{state_updating_resumes_at:44L}}',
               "one_tick_varying": ["server_data.state_updating_resumes_at"]}
        self.assertEqual(block_entity_map.one_tick_capture(row),
                         {"text": row["one_tick_text"], "varying": row["one_tick_varying"]})
        for change in ({"type": "minecraft:hopper"}, {"type": "minecraft:trial_spawner"},
                       {"type": "minecraft:chest"}, {"one_tick_text": ""}):
            with patch.dict(row, change), self.assertRaises(ValueError):
                block_entity_map.one_tick_capture(row)
        del row["one_tick_varying"]
        with self.assertRaises(ValueError):
            block_entity_map.one_tick_capture(row)

    def test_block_entity_capture_and_piston_exception(self):
        registries = {"block_entity_type": ["chest", "piston"], "block": ["moving_piston", "chest"], "item": ["apple"]}
        rows = [{"block": "minecraft:moving_piston", "type": "minecraft:piston", "no_block_entity": True},
                {"block": "minecraft:chest", "type": "minecraft:chest", "text": '{id:"minecraft:chest",Items:[]}'}]
        with patch.object(block_entity_map, "SOURCE") as source, \
                patch.object(matrix, "generated_tables", return_value=([1, 0], [0, 0, 0], [0, 0, 0])), \
                patch.object(matrix, "HARNESS"), patch.object(matrix, "check_captures"), \
                patch.object(matrix, "extract_json", return_value={"types": rows}):
            source.read_text.return_value = ("public static final BlockEntityType<Chest> CHEST = register("
                                             "public static final BlockEntityType<Moving> PISTON = register(")
            def generate():
                return list(parity_map.block_entity_probes(registries, block_entity_map.VARIANTS))

            probes = generate()
            self.assertEqual([row["variant"] for row in probes], ["save_reload", "filled", "moving_piston"])
            self.assertTrue(all(row["details"]["restart"] for row in probes))
            self.assertEqual(snbt.parse(probes[1]["details"]["nbt"])["Items"][0]["Slot"], "0b")
            for change in ({"error": "no data"}, {"block": "minecraft:air"}, {"text": "{}"},
                           {"no_block_entity": True}, {"type": "minecraft:piston"}):
                with patch.dict(rows[1], change), self.assertRaises(ValueError):
                    generate()
            source.read_text.return_value = ""
            with self.assertRaises(ValueError):
                generate()

    def test_single_item_storage_and_missing_fill_item(self):
        for name, (field, item) in block_entity_map.SINGLE_ITEM.items():
            nbt = block_entity_map.fill(name, {}, [item])
            self.assertEqual(snbt.parse(nbt)[field]["id"], f'"minecraft:{item}"')
            with self.assertRaises(ValueError):
                block_entity_map.fill(name, {}, [])

    def test_hive_and_vault_require_nested_content(self):
        hive = block_entity_map.fill("beehive", {"bees": []}, [], ["bee"])
        bee, = snbt.parse(hive)["bees"]
        self.assertEqual(bee["entity_data"]["id"], '"minecraft:bee"')
        self.assertEqual(bee["min_ticks_in_hive"], "600")
        vault = block_entity_map.fill("vault", {"server_data": {}}, ["emerald"])
        data = snbt.parse(vault)["server_data"]
        self.assertEqual(data, {"items_to_eject": [{"id": '"minecraft:emerald"', "count": "1"}]})
        for name, capture in (("beehive", {"bees": []}), ("vault", {"server_data": {}})):
            with self.assertRaises(ValueError):
                block_entity_map.fill(name, capture, [])
            with self.assertRaises(ValueError):
                block_entity_map.fill(name, {}, ["emerald"], ["bee"])

    def test_item_targets_and_empty_hand_control(self):
        regs = {"item": ["air", "apple"], "block": ["stone"], "entity_type": ["pig"]}
        data = [{"name": "minecraft:air", "class": "AirItem"}, {"name": "minecraft:apple", "class": "Item"}]
        with patch.object(matrix, "extract_json", return_value=data):
            rows = list(parity_map.item_probes(regs, parity_map.ITEM_VARIANTS))
            self.assertEqual(len({r["id"] for r in rows}), 6)
            for i, row in enumerate(rows):
                details = row["details"]
                self.assertEqual(details["hand"], None if i < 3 else "minecraft:apple")
                self.assertIs(details["client"], True)
                self.assertEqual(details["player"], "Probe")
                self.assertEqual(details["slot"], 0)
                self.assertEqual(details["target"], (None, "minecraft:stone", "minecraft:pig")[i % 3])
                expected = ({"use_item": "Probe"}, {"use_on": ["Probe", *row["pos"]]},
                            {"interact": ["Probe", "minecraft:pig"]})
                self.assertEqual(details["action"], expected[i % 3])
            for bad in ({"item": ["apple"]}, {"block": []}, {"entity_type": []}):
                with self.assertRaises(ValueError):
                    list(parity_map.item_probes(regs | bad, ("air",)))
            data[0]["class"] = ""
            with self.assertRaises(ValueError):
                list(parity_map.item_probes(regs, ("entity",)))

    def test_variant_must_belong_to_registry(self):
        with self.assertRaisesRegex(ValueError, "variant"):
            list(parity_map.probes("entities", "placement"))
