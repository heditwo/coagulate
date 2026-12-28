import json
from pathlib import Path
import tempfile
import unittest
from argparse import Namespace
from unittest.mock import patch

from harness.suite import entity_inputs, matrix, proof, results, scenario
from harness.suite.records import read_json
from harness.suite.scenario import CONTROL_REPLIES
from harness.suite.__main__ import cases
from harness.suite.lab import run_folder


class Scenarios(unittest.TestCase):
    def test_publish_after_failure(self):
        with tempfile.TemporaryDirectory() as temp:
            cache = Path(temp)
            target = cache / "suite/runs/run"
            with patch("harness.suite.lab.CACHE", cache), patch("harness.suite.lab.AGENTS", cache / "suite"), \
                    patch("builtins.print"), self.assertRaisesRegex(RuntimeError, "failed"):
                with run_folder("run") as work:
                    (work / "case").mkdir()
                    (work / "case/report.json").write_text(json.dumps({"run": str(work / "case")}))
                    self.assertFalse(target.exists())
                    raise RuntimeError("failed")
            self.assertEqual(json.loads((target / "case/report.json").read_text())["run"], str(target / "case"))

    def test_saddle_sound_control_changes_only_silent_flag(self):
        pigs = {name: case for area, name, case in scenario.authored("nightly")
                if area == "gameplay" and name.startswith("saddle-pig")}
        silent = json.dumps(pigs["saddle-pig"])
        self.assertIn("NoAI:1b,Silent:1b", silent)
        self.assertEqual(json.dumps(pigs["saddle-pig-audible"]), silent.replace("Silent:1b", "Silent:0b"))
        delayed = pigs["saddle-pig-delayed"]
        self.assertEqual(delayed["at"], {"2": pigs["saddle-pig-audible"]["at"]["1"]})
        self.assertEqual(delayed | {"at": pigs["saddle-pig-audible"]["at"]}, pigs["saddle-pig-audible"])

    def test_rider_spawn_keeps_bob_at_spawn_and_preserves_the_effect_sequence(self):
        pigs = {name: case for area, name, case in scenario.authored("nightly")
                if area == "entities" and name.startswith("pig-rider-")}
        original, spawn = pigs["pig-rider-effects"], pigs["pig-rider-spawn"]
        self.assertEqual(spawn | {"setup": original["setup"]}, original)
        self.assertIn("tp Bob ", json.dumps(original["setup"]))
        self.assertNotIn("tp Bob ", json.dumps(spawn["setup"]))
        self.assertIn("summon minecraft:pig 5.5 -59 5.5 ", json.dumps(spawn["setup"]))
        self.assertEqual(spawn["setup"][-1], "ride Alice mount @e[tag=mount,limit=1]")
        permanent = pigs["pig-rider-infinite"]
        self.assertEqual(permanent | {"at": spawn["at"]}, spawn)
        self.assertEqual(json.dumps(permanent["at"]), json.dumps(spawn["at"]).replace(" speed 5 ", " speed infinite "))

    def test_vehicle_query_cannot_run_another_command(self):
        query = "execute as Alice on vehicle if entity @s[tag=mount]"
        self.assertTrue(scenario.observation_query(query))
        for invalid in (query + " run kill @s", query.replace("Alice", "@a"), query.replace("mount", "mount,limit=1")):
            self.assertFalse(scenario.observation_query(invalid))

    def test_authored(self):
        cases = list(scenario.authored("exhaustive"))
        self.assertTrue(cases)
        for spec in cases:
            case = scenario.compile_case(*spec)
            self.assertEqual(case["steps"][0]["rcon"], "tick freeze")
            ticks = spec[2]["ticks"]
            self.assertEqual(sum(s.get("rcon") == "tick step 1" for s in case["steps"]), ticks)
            self.assertFalse(any("expect" in s for s in case["steps"]))

    def test_client_actions_require_an_active_trace_owner(self):
        join = {"join": "Probe"}
        leave = {"leave": "Probe"}
        action = {"interact": ["Probe", "minecraft:pig"]}
        case = {"ticks": 1, "observe": {"players": "list"}}
        for setup in ([action], [action, join], [join, leave, action], [join, join],
                      [join, leave, join], [join, {"slot": ["Other", 0]}], [leave]):
            with self.assertRaises(ValueError):
                scenario.compile_case("gameplay", "unbound", case | {"setup": setup})
        with self.assertRaises(ValueError):
            scenario.compile_case("gameplay", "unbound", {"ticks": 1, "observe": {
                "block": {"client_block": ["Probe", 0, 65, 0]}}})

    def test_bad_cases(self):
        base = {"ticks": 1, "observe": {"output": "list"}}
        for change in ({"ticks": -1}, {"observe": {}}, {"at": {"2": ["list"]}},
                       {"setup": [{"rcon": "list", "expect": "x"}]}, {"oops": True}):
            with self.assertRaises(ValueError):
                scenario.compile_case("a", "b", base | change)
        with self.assertRaises(ValueError):
            scenario.compile_case("a", "../b", base)

    def test_malformed_sequences_do_not_create_observations(self):
        base = {"ticks": 1, "observe": {"output": "list"}}
        for change in ({"setup": "list"}, {"finish": {}}, {"at": {"1": "say hi"}}, {"at": []},
                       {"observe": {"": "list"}}, {"observe": {"x": {"sleep": 1}}},
                       {"observe": {"x": {"structure": "a"}}}, {"observe": {"x": "  "}},
                       *({"setup": [{"rcon": "list", "settle": n}]} for n in (-1, True, float("nan"), "1"))):
            with self.subTest(change=change), self.assertRaises(ValueError):
                scenario.compile_case("a", "b", base | change)
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            read_json('{"at":{"1":["list"],"1":["say hi"]}}')

    def test_same_reading_cannot_count_twice(self):
        block = {"client_block": ["Probe", 1, 64, 5]}
        for observe in ({"a": "list", "b": {"rcon": " list ", "settle": 1}},
                        {"a": block, "b": block}, {"a": "time query gametime"},
                        {"a": {"client_block": ["Probe", 1, True, 5]}}, {"a": {"client_block": []}}):
            with self.subTest(observe=observe), self.assertRaises(ValueError):
                scenario.compile_case("a", "b", {"ticks": 1, "observe": observe})

    def test_observations_cannot_modify_the_world(self):
        for command in ("forceload add 0 0", "forceload remove all", "forceload query 0 0 run kill @e",
                        "setblock 0 64 0 stone", "execute if entity @a run setblock 0 64 0 stone",
                        "execute unless entity @e[type=pig] run summon pig",
                        "execute in minecraft:overworld run kill @e",
                        "execute if block 0 64 0 stone run tick step 1",
                        "execute store result score p n run list", "data remove block 0 64 0 Items",
                        "list\nsummon pig", "time  query gametime", "data get  entity Probe Pos"):
            with self.subTest(command=command), self.assertRaisesRegex(ValueError, "Unsupported observation"):
                scenario.compile_case("a", "b", {"ticks": 1, "observe": {"write": command}})

    def test_order(self):
        case = scenario.compile_case("a", "b", {"ticks": 1, "at": {"1": ["say hi"]},
                                                 "observe": {"x": "list"}})
        self.assertEqual([s["rcon"] for s in case["steps"][-4:]],
                         ["say hi", "tick step 1", "time query gametime", "list"])

    def test_change_requires_named_entity_query(self):
        for change in ("mob", ["unknown"], ["players"], [1]):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "require_change"):
                scenario.compile_case("entities", "test", {
                    "ticks": 1, "observe": {"players": "list"}, "require_change": change})

    def test_runner_options(self):
        base = {"ticks": 1, "observe": {"output": "list"}, "profile": "default-offline",
                "setup": [{"join": "Probe"}],
                "at": {"1": [{"dig": ["Probe", 1, 64, 1, 3]}]}}
        compiled = scenario.compile_case("a", "b", base)
        self.assertNotIn("prelude", compiled)
        self.assertEqual(compiled["profile"], "default-offline")
        self.assertEqual(next(s["dig"] for s in compiled["steps"] if "dig" in s)[-1], 3)
        for commands in ([], ["gamerule spawn_mobs false"]):
            case = scenario.compile_case("a", "b", base | {"prelude": commands})
            self.assertEqual(case["prelude"], commands)
        for unsupported in ({"prelude": "list"}, {"capture_only": True}, {"negative_control": True},
                            {"reference_runs": 2}):
            with self.assertRaises(ValueError):
                scenario.compile_case("a", "b", base | unsupported)

    def test_templates(self):
        template = {"origin": [1, 2, 3], "palette": {"a": "stone", "b": "hopper"},
                    "layers": [[".a"], ["..", "b."]]}
        self.assertEqual(list(scenario.structure(template)), ["setblock 2 2 3 stone", "setblock 1 3 4 hopper"])
        self.assertEqual(list(scenario.structure("test:clock 1 2 3")), ["place template test:clock 1 2 3"])

    def test_shards_partition_filtered_cases(self):
        def partition(shard, real=False):
            args = Namespace(area="a", tier="fast", real_client=real, match="test-*", shards=2, shard=shard)
            return [name for _, name, _ in cases(args)]
        inputs = [("a", "test-1", {}), ("a", "test-real", {"client": "vanilla"}),
                  ("a", "skip", {}), ("a", "test-2", {}), ("b", "test-1", {}), ("a", "test-3", {})]
        with patch("harness.suite.__main__.authored", return_value=inputs), \
                patch("harness.suite.__main__.generated", return_value=()):
            self.assertEqual(partition(0), ["test-1", "test-3"])
            self.assertEqual(partition(1), ["test-2"])
            self.assertEqual(partition(0, True), ["test-real"])

    def test_interactions(self):
        for medium in (*matrix.ENVIRONMENTS, "effect-speed"):
            case = matrix.interaction("pig", medium, "drop")
            self.assertIn("summon pig", " ".join(case["setup"]))
            if medium in ("oak_boat", "minecart"):
                self.assertIn(f"execute if entity @e[type={medium},tag=vehicle]", case["setup"])
            elif not medium.startswith("effect-"):
                self.assertTrue(any(cmd.startswith("execute if block ") for cmd in case["setup"]))
            scenario.compile_case("entities", "pig", case)

    def test_shape_roles_and_face_direction(self):
        fields = dict(path_type_raw="OPEN", collision=0, outline=1, interaction=0, occlusion=0, support=2,
                      face_occlusion=[0, 0, 3, 0, 0, 0])
        data = {"shapes": [None] * 4, "states": [fields], "path_types": ["WALKABLE", "OPEN"]}
        report = {"sample": {"states": [{"id": 0, "properties": {"a": "1"}}]}}
        collisions, examples, paths = matrix.representatives(data, report)
        self.assertEqual(paths, {"OPEN": "sample[a=1]"})
        self.assertEqual(collisions, {0: "sample[a=1]"})
        self.assertEqual(set(examples), {0, 1, 2, 3})
        self.assertEqual(examples[3], ("sample[a=1]", "5 64 4"))
        data["shapes"].append(None)
        with self.assertRaises(ValueError):
            matrix.representatives(data, report)

    def test_oracle_inputs(self):
        for group in entity_inputs.inputs():
            self.assertTrue(group)
        cases = {name: case for _, name, case in entity_inputs.scenarios()}
        self.assertEqual(len(cases), sum(map(len, entity_inputs.inputs())))
        xp = cases["oracle-projectile-xp_orb_merge"]
        summons = [step for step in xp["setup"] if isinstance(step, str) and step.startswith("summon ")]
        self.assertEqual(len(summons), 41)
        self.assertEqual(len(set(summons)), len(summons))
        self.assertEqual(xp["observe"], {"entity1": "data get entity @e[tag=probe1,limit=1]"})
        pig = cases["oracle-mob-pig_step_slab"]
        self.assertIn("Motion:", pig["setup"][-1])
        self.assertIn("strict", pig["setup"][-2])
        for name, case in cases.items():
            self.assertNotIn("trace", case)
            scenario.compile_case("entities", name, case)

    def test_path_types_preserve_state_and_order(self):
        fields = dict(collision=0, outline=0, interaction=0, occlusion=0, support=0,
                      face_occlusion=[0] * 6)
        data = {"shapes": [None], "path_types": ["OPEN", "WALKABLE", "DOOR_OPEN"],
                "states": [fields | {"path_type_raw": t} for t in ("DOOR_OPEN", "DOOR_OPEN", "OPEN")]}
        report = {"test_door": {"states": [
            {"id": 0, "properties": {"half": "upper", "open": "true"}},
            {"id": 1, "properties": {"half": "lower", "open": "true"}}]},
            "air": {"states": [{"id": 2}]}}
        _, _, paths = matrix.representatives(data, report)
        self.assertEqual(list(paths), ["OPEN", "DOOR_OPEN"])
        case = matrix.pathing("zombie", paths["DOOR_OPEN"], raw=True)
        self.assertIn("execute if entity @e[type=villager,tag=target]", case["setup"])
        self.assertIn("setblock 8 65 5 test_door[half=lower,open=true] strict", case["setup"])
        self.assertIn("setblock 8 66 5 test_door[half=upper,open=true] strict", case["setup"])
        self.assertEqual(case["observe"]["terrain"], "execute if block 8 65 5 test_door[half=lower,open=true]")
        del data["states"][1]["path_type_raw"]
        with self.assertRaisesRegex(ValueError, "path_type_raw"):
            matrix.representatives(data, report)
        del data["path_types"]
        with self.assertRaisesRegex(ValueError, "path_types"):
            matrix.representatives(data, report)

    def test_extractor_pin_matches_codegen_sources(self):
        path, stamp = matrix.extractor_pin()
        self.assertEqual(matrix.EXTRACT_PINS[path.name], stamp)

    def test_extractor_pin_rejects_crossed_sources(self):
        first, second = matrix.EXTRACT_PINS.values()
        for key, stamp in matrix.EXTRACT_PINS.items():
            wrong = second if stamp == first else first
            with patch.object(matrix.subprocess, "check_output", return_value=f"{key}\n{wrong}\n"):
                with self.assertRaisesRegex(ValueError, "Unverified extractor"):
                    matrix.extractor_pin.__wrapped__()

    def test_versioned_extract_only(self):
        with tempfile.TemporaryDirectory() as folder:
            parent = Path(folder)
            path, source = matrix.extractor_pin()
            versioned = parent / "by-source" / path.name
            versioned.mkdir(parents=True)
            (parent / "blocks.json").write_text('["stale"]')
            stamp = versioned / "stamp-extract.sha256"
            with patch.object(matrix, "extractor_pin", return_value=(versioned, source)):
                for name in ("blocks.json", "entities.json"):
                    (versioned / name).write_text('["pinned"]')
                    stamp.write_text("0" * 64)
                    with self.assertRaisesRegex(ValueError, "extractor stamp"):
                        matrix.extract_json(name)
                    stamp.write_text(source[:16] + "0" * 48)
                    with self.assertRaisesRegex(ValueError, "extractor stamp"):
                        matrix.extract_json(name)
                    stamp.write_text(source)
                    self.assertEqual(matrix.extract_json(name), ["pinned"])
                    (versioned / name).write_text("[]")
                    with self.assertRaisesRegex(ValueError, "No records"):
                        matrix.extract_json(name)
                    (versioned / name).unlink()
                    with self.assertRaises(FileNotFoundError):
                        matrix.extract_json(name)

    def test_empty_block_report(self):
        extract = {"path_types": ["OPEN"], "states": [], "shapes": []}
        for report in ({}, {"air": {"states": []}}):
            with self.subTest(report=report), self.assertRaisesRegex(ValueError, "No block states"):
                matrix.representatives(extract, report)

    def test_stale_generated_block_properties(self):
        tables = ([0, 1], [0, 64], [0, 1], ["OPEN", "BLOCKED"])
        air = {"suffocating": False, "path_type_raw": "OPEN"}
        stone = {"suffocating": True, "path_type_raw": "BLOCKED"}
        with patch.object(matrix, "generated_tables", return_value=tables):
            matrix.check_block_tables([air, stone])
            for states in ([], [air], [air, stone | {"suffocating": False}],
                           [air, stone | {"path_type_raw": "OPEN"}]):
                with self.subTest(states=states), self.assertRaisesRegex(ValueError, "tools/codegen/gen.py"):
                    matrix.check_block_tables(states)

    @unittest.skipUnless((matrix.extractor_pin()[0] / "entities.json").exists(), "needs entity extract")
    def test_captured_entities(self):
        entities = matrix.extract_json("entities.json")
        self.assertTrue(any(entity["can_summon"] for entity in entities))

    @unittest.skipUnless((matrix.extractor_pin()[0] / "blocks.json").exists(), "needs block extract")
    def test_captured_blocks(self):
        data = matrix.extract_json("blocks.json")
        self.assertTrue(data["states"])
        self.assertTrue(data["shapes"])
        self.assertTrue({state["path_type_raw"] for state in data["states"]})

    @unittest.skipUnless((matrix.extractor_pin()[0] / "entities.json").exists()
                         and (scenario.HARNESS.parent / "pkg/vanilla/registry_data.blood").exists(),
                         "needs generated vanilla data")
    def test_matrix(self):
        names = set()
        for area, name, case in matrix.generated("nightly"):
            key = scenario.compile_case(area, name, case)["name"]
            self.assertNotIn(key, names)
            names.add(key)
        self.assertEqual(sum(name.startswith("entities--path-type-") for name in names), 34)
        for prefix in ("blocks--update-", "gameplay--use-", "entities--oracle-"):
            self.assertTrue(any(name.startswith(prefix) for name in names), prefix)


class Comparison(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.case = scenario.compile_case("entities", "test", {"ticks": 1, "observe": {"mob": "list"}})
        self.case["prelude"] = ["list"]
        self.rows = [{"phase": "prelude", "kind": "rcon", "input": "list", "output": "ok"}]
        for step in self.case["steps"]:
            tick, field = step["note"]
            output = f"The game time is {tick + 42} tick(s)" if field == "clock" else CONTROL_REPLIES.get(field, "ok")
            self.rows.append({"kind": "rcon", "phase": "steps", "input": step["rcon"], "output": output})
        for index, row in enumerate(self.rows):
            row["step"] = index

    def result(self, server):
        return json.dumps({"scenario": self.case["name"], "server": server, "steps": self.rows})

    def check(self, *diffs):
        for lane in ("java-ref", "coagulate"):
            path = self.folder / lane
            path.mkdir(exist_ok=True)
            (path / "result.json").write_text(self.result(lane))
        return results.verify(self.folder, self.case, diffs, int(bool(diffs)), False)

    def test_village_capture_needs_frozen_clock_and_spawn_data(self):
        villages = {name: scenario.compile_case(area, name, case)
                    for area, name, case in scenario.authored("nightly") if name.startswith("village-entities")}
        for name, count in (("village-entities", 10), ("village-entities-west", 13)):
            with self.subTest(name=name):
                self.check_village(villages[name], count)

    def check_village(self, case, count):
        self.case = case
        self.case["prelude"] = []
        self.rows = []
        attributes = ('[{id:"minecraft:follow_range",modifiers:'
                      '[{id:"minecraft:random_spawn_bonus",amount:0.1d}]}]')
        for index, step in enumerate(self.case["steps"]):
            field = step["note"][1]
            output = {"clock": "The game time is 42 tick(s)", "freeze": "The game is frozen",
                      "cat_variant": 'Cat has the following entity data: "minecraft:tabby"',
                      "cat_sound_variant": 'Cat has the following entity data: "minecraft:royal"'}.get(field, CONTROL_REPLIES.get(field, "ok"))
            if field.endswith("_attributes"):
                output = "Mob has the following entity data: " + attributes
            if field.endswith("_left_handed"):
                output = "Villager has the following entity data: 1b"
            self.rows.append(dict(step=index, phase="steps", kind="rcon", input=step["rcon"], output=output))
        self.assertEqual(self.check()["status"], "pass")
        (self.folder / "java-ref/result.json").write_text(self.result("java-ref"))
        ticks = proof.observations(self.folder, self.case, "java-ref")
        self.assertEqual([len(t) for t in ticks], [count])
        readings = [row for row in self.rows if row["input"].endswith(" attributes")]
        originals = [row["output"] for row in readings]
        for amount in ('"oops"', '"0.1d"', '[]', '{}', '1', '1b', '0.1f', '0.1', '1e999d'):
            with self.subTest(amount=amount):
                for row, original in zip(readings, originals, strict=True):
                    row["output"] = original.replace("amount:0.1d", "amount:" + amount)
                result = self.check()
                self.assertEqual(result["status"], "fail")
                self.assertEqual(result["observations_compared"], count - len(readings))
        for row, original in zip(readings, originals, strict=True):
            row["output"] = original
        for step, row in zip(self.case["steps"], self.rows, strict=True):
            field = step["note"][1]
            if field in ("arena", "setup"):
                continue
            original = row["output"]
            row["output"] = "The game time is 43 tick(s)" if field == "clock" else "No entity was found"
            with self.subTest(step=row["step"]):
                result = self.check()
                self.assertEqual(result["status"], "fail")
                self.assertEqual(result["observations_compared"], 0 if field in ("clock", "freeze") else count - 1)
            row["output"] = original
        bonus = '{id:"minecraft:random_spawn_bonus",amount:0.1d}'
        for bad in ("[]", '[{id:"minecraft:follow_range"}]', '[{id:"minecraft:armor"}]',
                    attributes.replace(bonus, bonus + "," + bonus),
                    "[" + attributes[1:-1] + "," + attributes[1:-1] + "]"):
            self.rows[-3]["output"] = "Villager has the following entity data: " + bad
            self.assertEqual(self.check()["observations_compared"], count - 1)
        self.rows[-2]["output"] = "Villager has the following entity data: 1"
        self.assertEqual(self.check()["observations_compared"], count - 2)
        self.rows.pop()
        self.assertEqual(self.check()["observations_compared"], 0)

    def test_same_stalled_clock_is_failure(self):
        self.assertEqual(self.check()["status"], "pass")
        self.rows[-2]["output"] = "The game time is 42 tick(s)"
        self.assertEqual(self.check()["status"], "fail")

    def test_require_distinct_entity_data_on_verified_ticks(self):
        query = "data get entity @e[type=pig,limit=1]"
        self.case = scenario.compile_case("entities", "test", {
            "prelude": ["list"], "ticks": 1, "observe": {"mob": query}, "require_change": ["mob"]})
        first, second = self.rows[4], self.rows[7]
        first["input"] = second["input"] = query
        prefix = "Pig has the following entity data: "
        first["output"] = prefix + "{A:1,B:2}"
        for unchanged in ("No entity was found", prefix + "{B:2,A:1}"):
            second["output"] = unchanged
            result = self.check()
            self.assertEqual((result["field"], result["observations_compared"]), ("mob.java-ref.no_change", 0))
        second["output"] = prefix + "{A:1,B:3}"
        self.assertEqual(self.check()["status"], "pass")
        second["output"] = first["output"]
        (self.folder / "coagulate/result.json").write_text(self.result("coagulate"))
        result = results.verify(self.folder, self.case, [], 0, False)
        self.assertEqual(result["field"], "mob.coagulate.no_change")
        second["output"] = prefix + "{A:1,B:3}"
        self.rows[6]["output"] = "The game time is 42 tick(s)"
        self.assertEqual(self.check()["observations_compared"], 0)

    def test_inventory_changes_need_distinct_valid_slots(self):
        query = "data get entity Probe Inventory"
        self.case = scenario.compile_case("gameplay", "test", {
            "prelude": ["list"], "ticks": 1, "observe": {"items": query}, "require_change": ["items"]})
        first, second = self.rows[4], self.rows[7]
        first["input"] = second["input"] = query
        prefix = "Probe has the following entity data: "
        apple = '{Slot:0b,count:1,id:"minecraft:apple"}'
        stone = '{Slot:1b,count:2,id:"minecraft:stone"}'
        first["output"] = prefix + f"[{apple},{stone}]"
        second["output"] = prefix + f"[{stone}]"
        self.assertEqual(self.check()["status"], "pass")
        for bad in (f"[{stone},{apple}]", f"[{stone},{stone}]", "[{}]", "{}",
                    f"[{stone}]".replace("1b", "1"), f"[{stone}]".replace("2", "2b"),
                    f"[{stone}]".replace("2", "0"), f"[{stone}]".replace("1b", "256b")):
            second["output"] = prefix + bad
            with self.subTest(bad=bad):
                result = self.check()
                self.assertEqual((result["status"], result["observations_compared"]), ("fail", 0))
        second["output"] = "Other has the following entity data: []"
        self.assertEqual(self.check()["observations_compared"], 0)

    def test_pig_attack_requires_damage_at_tick_six_and_a_complete_hurt_timer(self):
        spec = next(c for c in scenario.authored("nightly") if c[:2] == ("gameplay", "attack-pig"))
        plan = scenario.compile_case(*spec)
        self.assertEqual([step["note"][0] for step in plan["steps"] if "attack" in step], [6])
        self.assertEqual(len(results.observation_indices(plan)), 68)
        self.assertEqual(set(plan["require_change"]), {"health", "hurt_time", "motion"})
        for steps in (plan["steps"][:-1], [s for s in plan["steps"] if "attack" not in s]):
            with self.assertRaisesRegex(ValueError, "Incomplete pig attack"):
                results.verify_records(None, plan | {"steps": steps}, [], 0, True, results.EVIDENCE_VERSION, False)
        prefix = "Pig has the following entity data: "
        for tick, timer in ((0, 0), (5, 0), (6, 9), (7, 8), (14, 1), (15, 0), (16, 0)):
            self.assertTrue(results.pig_attack_reading(tick, "hurt_time", prefix + f"{timer}s"))
            self.assertFalse(results.pig_attack_reading(tick, "hurt_time", prefix + f"{timer + 1}s"))
        for field, value in (("health", "9.0f"), ("motion", "[0.0d, 0.0d, -0.4000000059604645d]")):
            self.assertTrue(results.pig_attack_reading(6, field, prefix + value))
            self.assertFalse(results.pig_attack_reading(5, field, prefix + value))
            self.assertFalse(results.pig_attack_reading(6, field, "No entity was found"))
            self.assertFalse(results.pig_attack_reading(6, field, prefix.replace("Pig", "Cow") + value))

    def test_invalid_vectors_cannot_prove_motion(self):
        prefix = "Pig has the following entity data: "
        for path in ("Pos", "Motion"):
            query = f"data get entity @e[type=pig,limit=1] {path}"
            self.case = scenario.compile_case("entities", "test", {
                "prelude": ["list"], "ticks": 1, "observe": {"mob": query}, "require_change": ["mob"]})
            first, second = self.rows[4], self.rows[7]
            first["input"] = second["input"] = query
            first["output"] = prefix + "[1d,2d,3d]"
            second["output"] = prefix + "[2d,2d,3d]"
            self.assertEqual(self.check()["status"], "pass")
            for bad in ("[]", "[1d,2d]", "[2d,2d,3f]", "[NaNd,2d,3d]", "[1e999d,2d,3d]", "1d"):
                second["output"] = prefix + bad
                with self.subTest(path=path, bad=bad):
                    result = self.check()
                    self.assertEqual((result["status"], result["observations_compared"]), ("fail", 0))

    def test_replay_and_change_detection_use_the_same_entity_rule(self):
        query = "data get entity @e[type=pig,limit=1] attributes"
        self.case = scenario.compile_case("entities", "test", {
            "prelude": ["list"], "ticks": 1, "observe": {"mob": query}, "require_change": ["mob"]})
        prefix = "Pig has the following entity data: "
        first, second = self.rows[4], self.rows[7]
        first["input"] = second["input"] = query
        first["output"] = prefix + '[{id: "a"}, {id: "b"}]'
        second["output"] = prefix + '[{id: "b"}, {id: "a"}]'
        with patch.object(results.compare_runs, "normalize_output", return_value=first["output"]):
            self.assertEqual(self.check()["field"], "mob.java-ref.no_change")
            ticks = proof.observations(self.folder, self.case, "java-ref")
            self.assertEqual(ticks[0], ticks[1])
        self.assertNotEqual(first["output"], second["output"])

    def test_nbt(self):
        diff = {"key": "step 7 rcon", "kind": "observation", "field": "output",
                "java": "Pig has the following entity data: {Pos:[1d,2d,3d]}",
                "coagulate": "Pig has the following entity data: {Pos:[1d,4d,3d]}"}
        result = self.check(diff)
        self.assertEqual((result["tick"], result["field"]), (1, "mob.Pos[1]"))
        self.assertEqual(self.check(diff | {"coagulate": "Unknown command"})["status"], "unsupported")

    def test_earliest_packet(self):
        packet = {"key": "update", "kind": "packet", "field": "count", "step": "step 4 join"}
        result = self.check(packet | {"step": "step 7 leave"}, packet)
        self.assertEqual((result["tick"], result["field"]), (0, "mob.update.count"))

    def test_pre_rename_report_keys(self):
        self.check()
        (self.folder / "coagulate").rename(self.folder / "coagula")
        (self.folder / "coagula/result.json").write_text(self.result("coagula"))
        diff = {"key": "step 7 rcon", "kind": "observation", "field": "output",
                "java": "Pig has the following entity data: {Pos:[1d,2d,3d]}",
                "coagula": "Pig has the following entity data: {Pos:[1d,4d,3d]}"}
        result = results.verify(self.folder, self.case, [diff], 1, False)
        self.assertEqual((result["field"], result["observations_compared"]), ("mob.Pos[1]", 2))
        diff["coagula"] = "Unknown command"
        self.assertEqual(results.verify(self.folder, self.case, [diff], 1, False)["status"], "unsupported")
        (self.folder / "coagulate").mkdir()
        result = results.verify(self.folder, self.case, [], 0, True)
        self.assertEqual((result["status"], result["observations_compared"]), ("fail", 0))

    def test_proof_requires_two_matching_vanilla_lanes(self):
        folder = self.folder / self.case["name"]
        folder.mkdir()
        (folder / "scenario.json").write_text(json.dumps(self.case))
        report = {"ok": True, "scenarios": [{"scenario": self.case["name"], "ok": True, "unknown": []}]}
        (self.folder / "report.json").write_text(json.dumps(report))
        for row, step in zip(self.rows[1:], self.case["steps"], strict=True):
            row["input"] = step["rcon"]
        for lane in ("java-ref", "coagulate"):
            directory = folder / lane
            directory.mkdir()
            path = directory / "result.json"
            path.write_text(self.result("java-ref"))
        self.assertEqual(len(proof.check(self.folder)["ticks"]), 2)
        (folder / "coagulate").rename(folder / "coagula")
        self.assertEqual([row["observations"] for row in proof.check(self.folder)["ticks"]], [1, 1])
        path = folder / "coagula/result.json"
        self.rows[-1]["output"] = "changed"
        path.write_text(self.result("java-ref"))
        with self.assertRaisesRegex(ValueError, "tick 1"):
            proof.check(self.folder)
        path.write_text(self.result("coagulate"))
        with self.assertRaisesRegex(ValueError, "wrong_result"):
            proof.check(self.folder)

    def test_missing_traces_fail_even_if_both_missing(self):
        self.case["steps"][1] = {"join": "Probe", "note": [0, "setup"]}
        result = self.check()
        self.assertEqual(result["status"], "fail")
        self.assertIn("join", result["field"])

    def test_trace_framing(self):
        path = self.folder / "sample.jsonl"
        first = '{"type":"header"}\n{"type":"frame","seq":0,"len":1,"hex":"00"}\n'
        for end in ("", '{"type":"end","frames":2}', '{"type":"end","frames":1,"errors":["bad"]}'):
            path.write_text(first + end)
            self.assertFalse(results.complete_trace(path))
        path.write_text(first + '{"type":"end","frames":1,"errors":[]}\n')
        self.assertTrue(results.complete_trace(path))
        valid = path.read_text()
        for replacement in ('"seq":2,"seq":0', '"seq":0,"t":NaN', '"seq":0,"t":1e900'):
            path.write_text(valid.replace('"seq":0', replacement))
            with self.assertRaises(ValueError):
                results.complete_trace(path)
        for old, new in [('"seq":0', '"seq":1'), ('"seq":0', '"seq":false'),
                         ('"len":1', '"len":2'), ('"00"', '"zz"'), ('"00"', '"0"'),
                         ('"frames":1', '"frames":true'), (',"errors":[]', '')]:
            path.write_text(valid.replace(old, new))
            self.assertFalse(results.complete_trace(path))
