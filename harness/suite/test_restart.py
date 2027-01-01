from argparse import Namespace
import json
import re
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from harness.diff import plan
from harness.joinkit.wire import Tag
from harness.suite import __main__ as suite
from harness.suite.lab import REQUIRED_SEED_SITES, agent_sites
from harness.suite.results import EXECUTION_ERROR, verify
from harness.suite.saved import reload_plan
from harness.suite.scenario import CONTROL_REPLIES, compile_case
from harness.suite.test_saved import saved_tag


def block_reply(block):
    payload = re.sub(r'("Slot": \d+)', r'\1b', json.dumps(block))
    return "-1, 64, 5 has the following block data: " + payload


class RestartControls(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.folder = Path(work.name)
        self.scenario = compile_case("test", "chest", {
            "ticks": 1, "prelude": [], "observe": {"sink": "data get block -1 64 5"},
            "saved_containers": ["sink"], "finish": [{"save": True}]}) | {"restart": True}
        self.block = {"x": -1, "y": 64, "z": 5, "id": "minecraft:chest",
                      "Items": [{"Slot": 0, "id": "minecraft:apple", "count": 1}]}
        self.starts = {"before": {"container": "id", "started": "2026-12-01T00:00:00Z"},
                       "after": {"container": "id", "started": "2026-12-01T00:01:00Z"}}
        self.probe = reload_plan(self.scenario)
        self.reload = self.result(self.probe)
        for lane in ("java-ref", "coagulate"):
            root = self.folder / lane
            (root / "reload").mkdir(parents=True)
            (root / "result.json").write_text(json.dumps(self.result(self.scenario)))
            (root / "restart.json").write_text(json.dumps(self.starts))
            (root / "reload/result.json").write_text(json.dumps(self.reload))

    def result(self, scenario):
        rows = plan.expected(scenario)
        for step, row in zip(scenario["steps"], rows, strict=True):
            row["output"] = "ok"
            if row["kind"] == "save":
                row["output"] = "Saving the game (this may take a moment!)Saved the game"
            if row["input"] == "tick freeze":
                row["output"] = "The game is frozen"
            if row["kind"] == "rcon" and row["input"].startswith("item replace block"):
                row["output"] = "Replaced 1 slot(s) at -1, 64, 5 with [Apple]"
            if row["input"] == "forceload add -16 -16 15 15":
                row["output"] = "No chunks were marked for force loading"
            if "note" in step and step["note"][1] in CONTROL_REPLIES:
                row["output"] = CONTROL_REPLIES[step["note"][1]]
            if row["kind"] == "rcon" and row["input"].startswith("data get"):
                row["output"] = block_reply(self.block)
            if row["input"] == "time query gametime":
                row["output"] = f"The game time is {step['note'][0]} tick(s)"
        return {"scenario": scenario["name"], "steps": rows, "server": "java-ref"}

    def check(self, *diffs):
        chunks = {(-1, 0): {"xPos": -1, "zPos": 0, "block_entities": [self.block]}}
        with patch("harness.suite.saved.anvil.read_nbt_file", return_value={"Data": {"Time": 1}}), \
                patch("harness.suite.saved.anvil.read_chunks", return_value={k: saved_tag(v) for k, v in chunks.items()}):
            return verify(self.folder, self.scenario, diffs, int(bool(diffs)), True)

    def test_world_difference_does_not_hide_earlier_command_error(self):
        diff = {"kind": "world", "key": "chunk", "field": "block_entities"}
        self.assertEqual(self.check(diff)["field"], "finish.save.block_entities")
        path = self.folder / "coagulate/result.json"
        result = json.loads(path.read_text())
        result["steps"][1]["output"] = "An unexpected error occurred while trying to execute that command"
        path.write_text(json.dumps(result))
        failed = self.check(diff)
        self.assertEqual((failed["field"], failed["observations_compared"]), ("arena.coagulate.command_error", 0))

    def test_identical_initial_stack_loss(self):
        command = "item replace block -1 64 5 container.0 with apple 1"
        self.scenario["steps"].insert(2, {"rcon": command, "note": [0, "setup"]})
        for lane in ("java-ref", "coagulate"):
            (self.folder / lane / "result.json").write_text(json.dumps(self.result(self.scenario)))
        self.assertEqual(self.check()["status"], "pass")
        self.block["Items"] = []
        for lane in ("java-ref", "coagulate"):
            root = self.folder / lane
            (root / "result.json").write_text(json.dumps(self.result(self.scenario)))
            (root / "reload/result.json").write_text(json.dumps(self.result(self.probe)))
        result = self.check()
        self.assertEqual(result["field"], "sink.java-ref.initial_stack")
        self.assertEqual(result["observations_compared"], 0)

    def test_prefilled_stack_lost_or_duplicated_in_both_lanes_and_saves(self):
        command = 'setblock -1 64 5 chest{Items:[{Slot:0b,id:"minecraft:apple",count:1}]}'
        self.scenario["steps"].insert(2, {"rcon": command, "note": [0, "setup"]})
        apple, = self.block["Items"]
        for contents in ([apple], [], [apple, apple | {"Slot": 1}]):
            self.block["Items"] = contents
            for lane in ("java-ref", "coagulate"):
                root = self.folder / lane
                (root / "result.json").write_text(json.dumps(self.result(self.scenario)))
                (root / "reload/result.json").write_text(json.dumps(self.result(self.probe)))
            result = self.check()
            if len(contents) == 1:
                self.assertEqual(result["status"], "pass")
            else:
                self.assertEqual(result["field"], "sink.java-ref.initial_stack")
                self.assertEqual(result["observations_compared"], 0)

    def test_missing_initial_reply_excludes_later_inventory_readings(self):
        command = "item replace block -1 64 5 container.0 with apple 1"
        self.scenario["steps"].insert(2, {"rcon": command, "note": [0, "setup"]})
        result = self.result(self.scenario)
        first = next(row for row in result["steps"] if row["input"] == "data get block -1 64 5")
        first["output"] = None
        for lane in ("java-ref", "coagulate"):
            (self.folder / lane / "result.json").write_text(json.dumps(result))
        failed = self.check()
        self.assertEqual((failed["status"], failed["observations_compared"]), ("fail", 0))

    def test_unobserved_replaced_slot(self):
        self.check_unobserved_container("item replace block 7 64 5 container.1 with apple 1")

    def test_unobserved_prefilled_container(self):
        self.check_unobserved_container('setblock 7 64 5 chest{Items:[{Slot:0b,id:"minecraft:apple",count:1}]}')

    def check_unobserved_container(self, command):
        with self.assertRaisesRegex(ValueError, "Missing tick 0 inventory query"):
            compile_case("test", "missing", {"ticks": 1, "setup": [command], "observe": {"players": "list"}})
        self.scenario["steps"].insert(2, {"rcon": command, "note": [0, "setup"]})
        for lane in ("java-ref", "coagulate"):
            (self.folder / lane / "result.json").write_text(json.dumps(self.result(self.scenario)))
        failed = self.check()
        self.assertIn("Missing tick 0 inventory query", failed["detail"])
        self.assertEqual(failed["observations_compared"], 0)

    def test_failed_flush_does_not_accept_an_old_world(self):
        for lane in ("java-ref", "coagulate"):
            path = self.folder / lane / "result.json"
            result = json.loads(path.read_text())
            result["steps"][-1]["output"] = "Saving failed"
            path.write_text(json.dumps(result))
        self.assertEqual(self.check()["field"], "finish.save.java-ref.save_failed")

    def test_missing_world_report_points_to_save(self):
        diff = {"kind": "run", "key": "java-ref/world", "field": ""}
        with patch("harness.suite.results.world_problem", return_value="missing_world"):
            self.assertEqual(self.check(diff)["field"], "finish.save.java-ref.missing_world")

    def test_restart_does_not_inflate_counts(self):
        self.assertEqual(self.check(), dict(status="pass", observations_planned=2,
                                           observations_compared=2, observations_equal=2))
        (self.folder / "coagulate/reload/result.json").unlink()
        self.assertEqual(self.check()["status"], "fail")

    def test_shard_only_selected_restart_cases(self):
        args = Namespace(tier="fast", area=None, match="*", restart=True, real_client=False, shards=2, shard=0)
        cases = [("a", "unrelated", {}), ("a", "first", self.scenario), ("a", "second", self.scenario)]
        with patch.object(suite, "authored", return_value=cases), patch.object(suite, "generated") as generated:
            self.assertEqual(list(suite.cases(args)), [cases[1]])
            args.shard = 1
            self.assertEqual(list(suite.cases(args)), [cases[2]])
            generated.assert_not_called()

    def test_inventory_change_ignores_timer_and_slot_order(self):
        self.scenario["require_change"] = ["sink"]
        self.block["Items"].append({"Slot": 2, "id": "minecraft:coal", "count": 2})
        for count in (2, 1):
            for lane in ("java-ref", "coagulate"):
                result = self.result(self.scenario)
                row = next(r for r in result["steps"] if r["input"] == "data get block -1 64 5")
                earlier = self.block | {"lit_time_remaining": 8, "Items": [
                    self.block["Items"][1] | {"count": count}, self.block["Items"][0]]}
                row["output"] = block_reply(earlier)
                root = self.folder / lane
                (root / "result.json").write_text(json.dumps(result))
                (root / "reload/result.json").write_text(json.dumps(self.result(self.probe)))
            result = self.check()
            if count == 2:
                self.assertEqual((result["field"], result["observations_compared"]), ("sink.java-ref.no_change", 0))
            else:
                self.assertEqual(result["status"], "pass")

    def test_same_loss_on_restart(self):
        self.reload["steps"][-1]["output"] = self.reload["steps"][-1]["output"].replace('"count": 1', '"count": 2')
        for lane in ("java-ref", "coagulate"):
            (self.folder / lane / "reload/result.json").write_text(json.dumps(self.reload))
        self.assertIn("reload.saved_container.sink", self.check()["field"])

    def write_stacks(self, live, saved, reload):
        def set_components(components):
            item = self.block["Items"][0]
            if components is None:
                item.pop("components", None)
            else:
                item["components"] = {"minecraft:custom_data": components}

        for lane in ("java-ref", "coagulate"):
            root = self.folder / lane
            set_components(live)
            (root / "result.json").write_text(json.dumps(self.result(self.scenario)))
            set_components(reload)
            (root / "reload/result.json").write_text(json.dumps(self.result(self.probe)))
        set_components(saved)

    def test_identical_component_loss_in_both_lanes(self):
        data = {"label": "apple", "nested": {"values": ["first", "second"]}}
        self.write_stacks(data, data, data)
        self.assertEqual(self.check()["status"], "pass")
        for stored, loaded, field in (
                (None, None, "java-ref.saved_container.sink"),
                (None, data, "java-ref.saved_container.sink"),
                (data, None, "java-ref.reload.saved_container.sink"),
                (data, {"label": "apple"}, "java-ref.reload.saved_container.sink")):
            with self.subTest(stored=stored, loaded=loaded):
                self.write_stacks(data, stored, loaded)
                self.assertIn(field, self.check()["field"])

    def test_component_type_changes_at_each_stage(self):
        live = {"flag": 1}
        self.write_stacks(live, {"flag": Tag("byte", 1)}, live)
        self.assertIn("java-ref.saved_container.sink", self.check()["field"])
        self.write_stacks(live, {"flag": Tag("int", 1)}, live)
        self.assertEqual(self.check()["status"], "pass")
        for lane in ("java-ref", "coagulate"):
            path = self.folder / lane / "reload/result.json"
            result = json.loads(path.read_text())
            last = result["steps"][-1]
            last["output"] = last["output"].replace('"flag": 1', '"flag": 1b')
            path.write_text(json.dumps(result))
        self.assertIn("java-ref.reload.saved_container.sink", self.check()["field"])

    def test_agent_evidence_for_each_vanilla_start(self):
        evidence = self.folder / "evidence"
        evidence.mkdir()
        for count in range(1, 6):
            (evidence / f"sites-{count}.txt").write_text("\n".join(sorted(REQUIRED_SEED_SITES)))
            for self_test, expected in ((False, 2), (True, 4)):
                with self.subTest(count=count, self_test=self_test):
                    if count == expected:
                        self.assertEqual(len(agent_sites(self.folder, self_test, False, restart=True)), expected)
                    else:
                        with self.assertRaisesRegex(ValueError, "seed agent evidence"):
                            agent_sites(self.folder, self_test, False, restart=True)

    def test_joined_restart_needs_the_spawn_finder_only_in_the_first_starts(self):
        # A restarted JVM has no player join (#7622).
        evidence = self.folder / "evidence"
        evidence.mkdir()
        spawn = "net/minecraft/server/level/PlayerSpawnFinder"
        for with_spawn, ok in ((2, True), (4, False), (1, False), (0, False)):
            for index in range(4):
                sites = sorted(REQUIRED_SEED_SITES | ({spawn} if index < with_spawn else set()))
                (evidence / f"sites-{index}.txt").write_text("\n".join(sites))
            with self.subTest(with_spawn=with_spawn):
                if ok:
                    self.assertEqual(len(agent_sites(self.folder, True, False, restart=True, joined=True)), 4)
                else:
                    with self.assertRaisesRegex(ValueError, "seed agent evidence"):
                        agent_sites(self.folder, True, False, restart=True, joined=True)

    def test_wrong_restart(self):
        for change in ({"container": "new"}, self.starts["before"], {"started": ""},
                       {"started": "2026-11-30T23:59:59Z"}):
            data = self.starts | {"after": self.starts["after"] | change}
            (self.folder / "java-ref/restart.json").write_text(json.dumps(data))
            self.assertEqual(self.check()["status"], "fail")

    def test_reload_setup_errors(self):
        lanes = ("java-ref", "coagulate")
        for index in (0, 1):
            for affected in (lanes, lanes[:1], lanes[1:]):
                with self.subTest(index=index, affected=affected):
                    for lane in lanes:
                        result = self.result(self.probe)
                        if lane in affected:
                            result["steps"][index]["output"] = EXECUTION_ERROR
                        (self.folder / lane / "reload/result.json").write_text(json.dumps(result))
                    result = self.check()
                    self.assertEqual((result["status"], result["observations_compared"]), ("fail", 0))
                    self.assertIn(self.probe["steps"][index]["rcon"], result["detail"])

    def test_release_requires_restore_and_unchanged_timers(self):
        self.scenario = compile_case("test", "chest", {
            "ticks": 1, "prelude": [], "observe": {"sink": "data get block -1 64 5"},
            "saved_containers": ["sink"], "finish": ["forceload remove -16 -16 15 15", {"save": True}]
        }) | {"restart": True}
        self.block["lit_time_remaining"] = 1578
        live = self.result(self.scenario)
        reload = self.result(reload_plan(self.scenario))

        def compare():
            for lane in ("java-ref", "coagulate"):
                (self.folder / lane / "result.json").write_text(json.dumps(live))
                (self.folder / lane / "reload/result.json").write_text(json.dumps(reload))
            return self.check()

        self.assertEqual(compare()["status"], "fail")
        reload["steps"][1]["output"] = (
            "Marked 4 chunks in minecraft:overworld from [-1, -1] to [0, 0] to be force loaded")
        self.assertIn("arena_release", compare()["field"])
        live["steps"][-2]["output"] = (
            "Unmarked 4 chunks in minecraft:overworld from [-1, -1] to [0, 0] for force loading")
        self.assertEqual(compare()["status"], "pass")
        row = reload["steps"][-1]
        row["output"] = row["output"].replace("1578", "1493")
        self.assertIn("reload.block_data.sink", compare()["field"])

    def test_reload_setup_replies(self):
        for reply, status in (("No chunks were marked for force loading", "pass"),
                              ("Marked 4 chunks in minecraft:overworld from [-1, -1] to [0, 0] to be force loaded", "pass"),
                              ("Unknown command", "fail"), ("The game is frozen", "fail")):
            with self.subTest(reply=reply):
                self.reload["steps"][1]["output"] = reply
                for lane in ("java-ref", "coagulate"):
                    (self.folder / lane / "reload/result.json").write_text(json.dumps(self.reload))
                self.assertEqual(self.check()["status"], status)

    def test_reload_setup_must_match_between_lanes(self):
        self.reload["steps"][1]["output"] = (
            "Marked 4 chunks in minecraft:overworld from [-1, -1] to [0, 0] to be force loaded")
        (self.folder / "coagulate/reload/result.json").write_text(json.dumps(self.reload))
        self.assertIn("reload.mismatch", self.check()["field"])

    def test_invalid_probe(self):
        for change in ({"server": "coagulate"}, {"error": "runner failed"}, {"steps": self.reload["steps"][:-1]},
                       {"steps": self.reload["steps"][::-1]}):
            (self.folder / "coagulate/reload/result.json").write_text(json.dumps(self.reload | change))
            self.assertEqual(self.check()["status"], "fail")

    def test_different_reloaded_nbt(self):
        self.block["Lock"] = "locked"
        (self.folder / "coagulate/reload/result.json").write_text(json.dumps(self.result(self.probe)))
        self.assertIn("reload.mismatch", self.check()["field"])
