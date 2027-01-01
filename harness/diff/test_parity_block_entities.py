"""Checks for block entity identity and reads across a restart."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from harness.diff import plan
from harness.diff.parity_fixtures import flat_steps
from harness.diff import parity_block_entities as entities, parity_map


class BlockEntityTest(unittest.TestCase):
    def setUp(self):
        self.probe = {"id": "block_entity_type/chest/save_reload", "entry": "minecraft:chest",
                      "registry": "block_entity_type", "variant": "save_reload", "pos": [8, 65, 8],
                      "details": {"client": False, "restart": True, "block": "minecraft:chest", "nbt": None,
                                  "ticks": [0, 1, 4, 20], "seed": 123456789}}

    def test_restart_keeps_server_logs_on_success_and_failure(self):
        for server in entities.orchestrate.SERVERS:
            for failures in ((), ("up",), ("logs",), ("up", "logs")):
                with self.subTest(server=server, failures=failures), TemporaryDirectory() as tmp:
                    folder = Path(tmp)
                    lane = folder / server
                    starts = [{"container": "same", "started": f"2026-12-29T00:00:0{i}Z"} for i in (1, 2)]

                    def compose(command, *args, env, log_file=None):
                        if command == "logs":
                            self.assertEqual(args, ("--no-color", server))
                            log_file.write(f"{server}-1 | restart output".encode())
                        if command in failures:
                            raise RuntimeError(command)

                    with (patch.object(entities, "started", side_effect=starts),
                          patch.object(entities.orchestrate, "compose", side_effect=compose),
                          patch.object(entities.orchestrate, "copy_world", return_value=None)):
                        if "up" in failures:
                            with self.assertRaisesRegex(RuntimeError, "^up$"):
                                entities.restart_lane(server, {}, folder / "case.json", folder)
                        else:
                            entities.restart_lane(server, {}, folder / "case.json", folder)
                    self.assertEqual((lane / "server.log").read_text(), f"{server}-1 | restart output")
                    self.assertEqual((lane / "server-log-error.txt").exists(), "logs" in failures)

    def lane(self, reload):
        scenario, owners = entities.scenario([self.probe], reload=reload)
        result = {"scenario": scenario["name"], "steps": flat_steps(scenario)}
        clock = 202 if reload else plan.FREEZE_TIME
        for step in result["steps"]:
            command = str(step["input"])
            if command.startswith("tick step "):
                clock += int(command.split()[-1])
            if command == "time query gametime":
                step["output"] = f"The game time is {clock} tick(s)"
            if step["step"] in owners:
                step["output"] = '8, 65, 8 has the following block data: {x:8,y:65,z:8,id:"minecraft:chest",Items:[]}'
        return result["steps"], lambda: entities.observations(scenario, owners, result)

    def test_bad_prelude(self):
        steps, observe = self.lane(False)
        for index in range(5):
            with patch.dict(steps[index], output="Unknown command"), self.assertRaisesRegex(ValueError, f"step {index}"):
                observe()

    def test_setup_and_wait_replies_in_each_phase(self):
        for reload in (False, True):
            steps, observe = self.lane(reload)
            for step in steps:
                if step["kind"] == "wait_ticks" or str(step["input"]).startswith("forceload "):
                    with patch.dict(step, output="failed"), self.assertRaises(ValueError):
                        observe()
                    with patch.dict(step), self.assertRaises(ValueError):
                        del step["output"]
                        observe()

    def test_reload_never_replaces_the_target(self):
        live, before = self.lane(False)
        reload, after = self.lane(True)
        self.assertIn("setblock 8 65 8 minecraft:chest strict", [s["input"] for s in live])
        self.assertEqual(reload[0]["input"], "tick freeze")
        self.assertFalse(any(str(s["input"]).startswith("setblock") for s in reload))
        self.assertEqual(list(before() | after()), parity_map.planned_reads(self.probe))

    def test_invalid_restart_preserves_save_failures(self):
        out = Path(self.enterContext(TemporaryDirectory()))
        (out / "cases").mkdir()
        lanes = {"java-ref": {}, "coagulate": {}}
        diffs = []

        def restart(server, env, path, folder):
            lane = folder / server
            lane.mkdir()
            (lane / "result.json").write_text('{"server":"wrong","server":"' + server + '"}')

        with (patch.object(entities, "restart_lane", side_effect=restart),
              patch.object(entities, "verify_save", side_effect=ValueError("missing save")),
              patch.object(entities.compare_runs, "compare_scenario", return_value={"diffs": []})):
            entities.reload_batch([self.probe], out, {}, lanes, diffs)
        for server, reads in lanes.items():
            self.assertEqual(reads, {})
            self.assertEqual([d["error"] for d in diffs if d["server"] == server],
                             ["Duplicate field in JSON", "missing save"])

    def test_piston_extension_and_restart(self):
        self.probe.update(variant="moving_piston", id="block_entity_type/piston/moving_piston",
                          entry="minecraft:piston")
        self.probe["details"].update(ticks=[0, 1], block="minecraft:moving_piston")
        live, before = self.lane(False)
        reload, after = self.lane(True)
        self.assertIn("setblock 7 65 8 minecraft:piston[facing=east]", [s["input"] for s in live])
        self.assertFalse(any(str(s["input"]).startswith("setblock") for s in reload))
        queries = [s for s in live if s["input"] == "data get block 8 65 8"]
        for step, progress in zip(queries, ("0.0f", "0.5f"), strict=True):
            step["output"] = ('8, 65, 8 has the following block data: {x:8,y:65,z:8,id:"minecraft:piston",'
                              'facing:5b,source:1b,extending:1b,components:{},blockState:{id:"minecraft:piston_head",'
                              'properties:{short:"false",facing:"east",type:"normal"}},progress:' + progress + '}')
        with self.assertRaisesRegex(ValueError, "remains"):
            after()
        for step in reload:
            if step["input"] == "data get block 8 65 8":
                step["output"] = entities.NO_ENTITY
        self.assertEqual(list(before() | after()), parity_map.planned_reads(self.probe))
        queries[1]["output"] = queries[0]["output"]
        with self.assertRaisesRegex(ValueError, "moving piston"):
            before()
        queries[1]["output"] = entities.NO_ENTITY
        self.assertNotIn((self.probe["id"], "live", 1), before())

    def test_query_mismatch_counts_once_in_its_own_phase(self):
        second = dict(self.probe, id="block_entity_type/barrel/save_reload", entry="minecraft:barrel",
                      pos=[8, 65, 24], details=dict(self.probe["details"], block="minecraft:barrel"))
        probes = [self.probe, second]
        for phase in ("live", "reload"):
            _, owners = entities.scenario(probes, reload=phase == "reload")
            index = next(i for i, pair in owners.items() if pair == (second, 4))
            diffs = [{"kind": "observation", "field": "output", "key": f"step {index} rcon: data get block"}]
            entities.assign_reads(diffs, owners, phase)
            reads = {key: "a" for p in probes for key in parity_map.planned_reads(p)}
            changed = reads.copy()
            changed[second["id"], phase, 4] = "b"
            report = parity_map.batch_report(probes, {"java-ref": reads, "coagulate": changed}, diffs)
            self.assertEqual([r["diffs"] for r in report["parity"]], [0, 1])
            self.assertEqual(report["unassigned"], [])

    def test_wrong_clock_identity_and_coordinate_fail_each_phase(self):
        for reload in (False, True):
            for old, new in (("minecraft:chest", "minecraft:barrel"), ("x:8", "x:9"), ("8, 65", "9, 65")):
                steps, observe = self.lane(reload)
                row = next(s for s in steps if s["input"] == "data get block 8 65 8")
                row["output"] = row["output"].replace(old, new)
                with self.assertRaises(ValueError):
                    observe()
            steps, observe = self.lane(reload)
            steps[-2]["output"] = "The game time is 155 tick(s)"
            with self.assertRaisesRegex(ValueError, "clock"):
                observe()

    def test_invalid_fill_data_cannot_change_identity(self):
        self.probe.update(variant="filled", id="block_entity_type/chest/filled")
        for nbt in (None, "{}", "[]", "{x:0}", '{id:"minecraft:barrel"}', "{Items:[]}\nstop"):
            self.probe["details"]["nbt"] = nbt
            with self.assertRaises(ValueError):
                entities.scenario([self.probe])

    def test_bad_reads_keep_other_evidence_but_invalidate_the_batch(self):
        second = dict(self.probe, id="block_entity_type/barrel/save_reload", entry="minecraft:barrel",
                      pos=[8, 65, 24], details=dict(self.probe["details"], block="minecraft:barrel"))
        probes = [self.probe, second]
        diffs, reads = [], {}
        for phase in ("live", "reload"):
            scenario, owners = entities.scenario(probes, reload=phase == "reload")
            steps = flat_steps(scenario)
            clock = plan.FREEZE_TIME
            for step in steps:
                if str(step["input"]).startswith("tick step "):
                    clock += int(step["input"].split()[-1])
                if step["input"] == "time query gametime":
                    step["output"] = f"The game time is {clock} tick(s)"
                if step["step"] in owners:
                    probe, tick = owners[step["step"]]
                    z = probe["pos"][2]
                    step["output"] = (f'8, 65, {z} has the following block data: '
                                      f'{{x:8,y:65,z:{z},id:"{probe["entry"]}"}}')
                    if probe == self.probe and tick == 1:
                        step["output"] = entities.NO_ENTITY
            result = {"scenario": scenario["name"], "server": "coagulate", "steps": steps}
            reads.update(entities.observations(scenario, owners, result, diffs=diffs))
            steps[-2]["output"] = "The game time is 121 tick(s)"
            with self.assertRaisesRegex(ValueError, "clock"):
                entities.observations(scenario, owners, result, diffs=[])
        self.assertEqual(len(reads), 14)
        self.assertEqual([(d["probe_id"], d["phase"], d["tick"]) for d in diffs],
                         [(self.probe["id"], phase, 1) for phase in ("live", "reload")])
        reference = {key: reads.get(key, "valid") for probe in probes for key in parity_map.planned_reads(probe)}
        report = parity_map.batch_report(probes, {"java-ref": reference, "coagulate": reads}, diffs)
        self.assertEqual([r["status"] for r in report["parity"]], ["missing", "missing"])
        self.assertEqual(len(report["missing_reads"]), 2)
        errors = []
        with patch.object(entities.anvil, "read_chunks", return_value={}), \
                patch.object(entities, "saved_container", side_effect=[ValueError("absent"), {}]):
            entities.verify_save(Path("coagulate"), probes, reads, "reload", diffs=errors)
        self.assertEqual([(d["kind"], d["probe_id"]) for d in errors], [("run", p["id"]) for p in probes])

    def test_fill_checks_typed_slot_and_item(self):
        self.probe.update(variant="filled", id="block_entity_type/chest/filled")
        item = '{Slot:0b,id:"minecraft:apple",count:1}'
        self.probe["details"]["nbt"] = "{Items:[" + item + "]}"
        steps, observe = self.lane(False)
        initial = next(s for s in steps if s["input"] == "data get block 8 65 8")
        original = initial["output"]
        for value in ("", item.replace("0b", "0"), item.replace("apple", "stone")):
            initial["output"] = original.replace("[]", "[" + value + "]")
            with self.assertRaisesRegex(ValueError, "contents"):
                observe()
        initial["output"] = original.replace("[]", "[" + item + "]")
        self.assertEqual(len(observe()), 4)

    def test_saved_data_must_match_final_typed_read(self):
        reads = self.lane(False)[1]()
        live = entities.snbt.parse(reads[self.probe["id"], "live", 20])
        saved = entities.component_value(live | {"keepPacked": "0b"}).value
        with patch.object(entities.anvil, "read_chunks", return_value={}), \
                patch.object(entities, "saved_container", return_value=saved):
            entities.verify_save(Path("."), [self.probe], reads, "live")
            flag = saved.pop("keepPacked")
            with self.assertRaisesRegex(ValueError, "final read"):
                entities.verify_save(Path("."), [self.probe], reads, "live")
            for value in ("0", "1b"):
                saved["keepPacked"] = entities.component_value(value)
                with self.assertRaisesRegex(ValueError, "final read"):
                    entities.verify_save(Path("."), [self.probe], reads, "live")
            saved["keepPacked"] = flag
            saved.pop("Items")
            with self.assertRaisesRegex(ValueError, "final read"):
                entities.verify_save(Path("."), [self.probe], reads, "live")
