from argparse import Namespace
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from harness.diff import plan
from harness.joinkit.wire import Tag
from harness.suite import __main__ as suite
from harness.suite.lab import agent_sites
from harness.suite.results import EXECUTION_ERROR, verify
from harness.suite.saved import reload_plan
from harness.suite.scenario import compile_case
from harness.suite.test_saved import saved_tag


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
            if row["input"] == "tick freeze":
                row["output"] = "The game is frozen"
            if row["input"] == "forceload add -16 -16 15 15":
                row["output"] = "No chunks were marked for force loading"
            if row["kind"] == "rcon" and row["input"].startswith("data get"):
                row["output"] = "-1, 64, 5 has the following block data: " + json.dumps(self.block)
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
                row["output"] = "-1, 64, 5 has the following block data: " + json.dumps(earlier)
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
            (evidence / f"sites-{count}.txt").write_text("test/RandomSupport\n")
            for self_test, expected in ((False, 2), (True, 4)):
                with self.subTest(count=count, self_test=self_test):
                    if count == expected:
                        self.assertEqual(len(agent_sites(self.folder, self_test, False, restart=True)), expected)
                    else:
                        with self.assertRaisesRegex(ValueError, "seed agent evidence"):
                            agent_sites(self.folder, self_test, False, restart=True)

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
