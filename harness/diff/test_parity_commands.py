"""Controls for isolated generated commands."""

from pathlib import Path
import unittest
from unittest.mock import patch

from harness.diff import parity_commands as commands, parity_lab, parity_map, parity_schedule
from harness.diff.parity_fixtures import flat_steps
from harness.joinkit.wire import Tag


class CommandTest(unittest.TestCase):
    def setUp(self):
        self.row = {"registry": "command", "id": "command/tag/1/execute/execute", "entry": "tag",
                    "variant": "execute", "class": "TagCommand", "pos": [8, 65, 8],
                    "details": {"command": "tag Probe list", "ticks": [0], "isolated": True, "available": True}}
        self.enterContext(patch("harness.suite.parity_map.probes", return_value=[self.row]))
        self.prepare_lane()

    def prepare_lane(self):
        self.case, self.owners, self.read = parity_lab.prepare([self.row])
        self.index, = self.owners
        self.steps = flat_steps(self.case)
        for step in self.steps:
            clock = "The game time is 50 tick(s)"
            if step["input"] == "time query gametime":
                step["output"] = clock
            if step["kind"] == "join":
                step["output"] = {"spawned": True, "whitelist": "Added Probe to the whitelist"}
            step["end_game_time"] = clock
        if "expect" not in self.steps[self.index]:
            self.steps[self.index]["output"] = "Probe has no tags"
        self.result = {"server": "java-ref", "scenario": self.case["name"], "steps": self.steps,
                       "bots": {"Probe": {"errors": [], "disconnect_reason": None}}}

    def test_isolated_and_bound_to_generated_command(self):
        row = dict(self.row, group="commands")
        batches = parity_schedule.queues([row, dict(row, id="second"), dict(row, entry="stop"),
                                          dict(row, variant="unavailable")])
        self.assertEqual([len(batch) for batch in batches["commands/execute"]], [1, 1])
        with self.assertRaises(ValueError):
            parity_lab.prepare([self.row, self.row])
        with self.assertRaises(parity_map.ManifestError):
            parity_lab.prepare([dict(self.row, details=dict(self.row["details"], command="stop"))])

    def test_command_reply_and_failures(self):
        reads = self.read(self.case, self.owners, self.result)
        self.assertEqual(reads, {(self.row["id"], "live", 0): "Probe has no tags"})
        for index, changes in ((self.index, {"output": None}), (self.index, {"output": "Unknown command"}),
                               (self.index, {"output": ""}),
                               (self.index, {"output": "tag <--[HERE]"}), (self.index, {"error": "timeout"}),
                               (self.index, {"output": commands.EXECUTION_ERROR}), (self.index, {"input": "list"}),
                               (self.index, {"end_game_time": "The game time is 51 tick(s)"}),
                               (self.index + 1, {"output": "The game time is 51 tick(s)"}), (-1, {"output": ""})):
            with patch.dict(self.steps[index], changes), self.assertRaises(ValueError):
                self.read(self.case, self.owners, self.result)
        with patch.dict(self.steps[self.index], output="Unknown command"):
            other = self.read(self.case, self.owners, dict(self.result, server="coagulate"))
        report = parity_map.batch_report([self.row], {"java-ref": reads, "coagulate": other}, [])
        self.assertEqual(report["parity"][0]["status"], "fail")

    def test_runfailed_requires_empty_history_and_rejects_other_test_commands(self):
        self.row["entry"] = "test"
        self.row["details"]["command"] = "test runfailed true"
        self.prepare_lane()
        self.assertEqual(list(self.read(self.case, self.owners, self.result).values()), ["No tests to run"])
        with patch.dict(self.steps[self.index], output="Running 1 test(s)..."), self.assertRaises(ValueError):
            self.read(self.case, self.owners, self.result)
        self.row["details"]["command"] = "test stop"
        with self.assertRaises(ValueError):
            parity_lab.prepare([self.row])

    def test_clearthese_requires_an_empty_pad_and_exact_input(self):
        self.row.update(entry="test", id="command/test/361/execute/execute")
        self.row["details"]["command"] = "test clearthese"
        unsupported = {}
        other = [dict(self.row, id=f"other-{i}", details=dict(self.row["details"], command=command))
                 for i, command in enumerate(("test clearthese 1", "test clearall", "test clearthese "))]
        batches = parity_schedule.queues([dict(row, group="commands") for row in [self.row, *other]],
                                         unsupported=unsupported)
        self.assertEqual(batches["commands/execute"], [[self.row]])
        self.assertEqual(set(unsupported), {row["id"] for row in other})
        self.prepare_lane()
        self.assertEqual(self.steps[self.index]["input"], "test clearthese")
        self.assertEqual(self.read(self.case, self.owners, self.result),
                         {(self.row["id"], "live", 0): "Could not find any tests to clear"})
        with patch.dict(self.steps[self.index], output="Cleared 1 structure(s)"), self.assertRaises(ValueError):
            self.read(self.case, self.owners, self.result)

    def test_created_instance_size_status_floor_and_spawn(self):
        self.row["entry"] = "test"
        self.row["details"]["command"] = "test create suite:probe 1 1 1"
        self.prepare_lane()
        record = self.steps[self.index + 2]
        reply = ('0, -59, 3 has the following block data: {x:0,y:-59,z:3,components:{},'
                 'id:"minecraft:test_instance_block",data:{size:[I;1,1,1],ignore_entities:0b,'
                 'test:"suite:probe",rotation:"none",status:"cleared"}}')
        record["output"] = reply
        self.assertEqual(list(self.read(self.case, self.owners, self.result).values()),
                         ["Created test setup for test suite:probe"])
        for old, new in (("1,1,1", "3,2,4"), ("cleared", "finished"), ("suite:probe", "suite:other"), ("z:3", "z:4")):
            with patch.dict(record, output=reply.replace(old, new)), self.assertRaises(ValueError):
                self.read(self.case, self.owners, self.result)
        with patch.dict(self.steps[self.index + 3], output="Test failed"), self.assertRaises(ValueError):
            self.read(self.case, self.owners, self.result)
        spawn = {"pos": Tag("int_array", [0, -59, 0]), "dimension": Tag("string", "minecraft:overworld")}
        level = Tag("compound", {"Data": Tag("compound", {"spawn": Tag("compound", spawn)})})
        saved = commands.parity_gametests.block_data(record) | {"keepPacked": "0b"}
        with (patch.object(commands, "login_identity", return_value=("profile", {})),
              patch.object(commands, "barrier_failure", return_value=None), patch.object(commands, "player_data"),
              patch.object(commands.anvil, "read_nbt_file", return_value=level),
              patch.object(commands.anvil, "read_chunks", return_value={}),
              patch.object(commands.parity_gametests, "saved_container", return_value=saved),
              patch.object(parity_lab, "saved_state", side_effect=lambda _, pos: {
                  (0, -59, 3): "minecraft:test_instance_block", (0, -58, 4): "minecraft:bedrock"}[pos]) as state):
            commands.verify_lane(Path("lane"), self.result)
            with patch.dict(spawn, pos=Tag("int_array", [1, -59, 0])), self.assertRaisesRegex(ValueError, "spawn"):
                commands.verify_lane(Path("lane"), self.result)
            state.side_effect = ["minecraft:test_instance_block", "minecraft:air"]
            with self.assertRaisesRegex(ValueError, "floor"):
                commands.verify_lane(Path("lane"), self.result)

    def test_login_barriers_and_save_are_required(self):
        folder = Path("lane")
        with patch.object(commands, "login_identity", return_value=("profile", {})), \
                patch.object(commands, "barrier_failure", return_value=None) as barrier, \
                patch.object(commands, "player_data") as player:
            commands.verify_lane(folder, self.result)
            player.assert_called_once_with(folder, "profile")
            barrier.return_value = self.index
            with self.assertRaises(ValueError):
                commands.verify_lane(folder, self.result)
