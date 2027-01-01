"""Controls for isolated generated commands."""

from pathlib import Path
import unittest
from unittest.mock import patch

from harness.diff import parity_commands as commands, parity_lab, parity_map, parity_schedule
from harness.diff.parity_fixtures import command_steps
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
        self.steps = command_steps(self.case)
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

    def test_new_roots_support_only_safe_forms(self):
        cases = (
            ("fill", "execute", "fill 8 65 8 8 65 8 minecraft:stone", True),
            ("fill", "execute", "fill 8 65 8 8 65 8 minecraft:stone destroy", True),
            ("clone", "execute", "clone 8 65 8 8 65 8 8 65 8 replace force", True),
            ("me", "execute", "me probe", True),
            ("msg", "execute", "msg Probe probe", True),
            ("tell", "redirect", "tell Probe probe", True),
            ("w", "redirect", "w Probe probe", True),
            ("random", "execute", "random reset *", True),
            ("random", "execute", "random reset suite:probe 1 true", True),
            ("random", "execute", "random value 1..2", False),
            ("random", "execute", "random roll 1..2 suite:probe", True),
            ("random", "execute", "random value 1..2 suite:probe", True),
            ("random", "execute", "random roll 1..2", False),
            ("rotate", "execute", "rotate Probe 0 0", True),
            ("rotate", "execute", "rotate Probe facing 8 65 8", True),
            ("defaultgamemode", "execute", "defaultgamemode survival", True),
            ("datapack", "execute", "datapack list", True),
            ("datapack", "execute", "datapack list available", True),
            ("datapack", "execute", "datapack list enabled", True),
            ("datapack", "execute", 'datapack create "probe" "probe"', True),
            ("datapack", "execute", 'datapack enable "probe"', False),
            ("datapack", "execute", 'datapack disable "probe"', False),
            ("datapack", "execute", 'datapack enable "probe" after "probe"', False),
        )
        for entry, variant, command, expected in cases:
            row = dict(self.row, entry=entry, variant=variant, id=f"command/{entry}/1/{variant}/{variant}",
                       details=dict(self.row["details"], command=command))
            with self.subTest(entry=entry, command=command):
                self.assertEqual(commands.supported(row), expected)

    def prepare_command(self, entry, variant, command):
        self.row.update(entry=entry, variant=variant, id=f"command/{entry}/1/{variant}/{variant}")
        self.row["details"]["command"] = command
        self.prepare_lane()

    def test_new_roots_scenario_setup_and_replies(self):
        cases = (
            ("fill", "execute", "fill 8 65 8 8 65 8 minecraft:stone", "Successfully filled 1 block(s)"),
            ("fill", "execute", "fill 8 65 8 8 65 8 minecraft:stone destroy",
             "Successfully filled 1 block(s)"),
            ("clone", "execute", "clone 8 65 8 8 65 8 8 65 8 replace force",
             "Successfully cloned 1 block(s)"),
            ("me", "execute", "me probe", ""),
            ("msg", "execute", "msg Probe probe", "You whisper to Probe: probe"),
            ("tell", "redirect", "tell Probe probe", "You whisper to Probe: probe"),
            ("w", "redirect", "w Probe probe", "You whisper to Probe: probe"),
            ("random", "execute", "random reset *", "Reset 0 random sequence(s)"),
            ("random", "execute", "random reset suite:probe", "Reset random sequence suite:probe"),
            ("rotate", "execute", "rotate Probe 0 0", "Rotated Probe"),
            ("defaultgamemode", "execute", "defaultgamemode survival", "The default game mode is now Survival Mode"),
            ("datapack", "execute", "datapack list", "There are 1 data pack(s) enabled: vanilla"),
            ("datapack", "execute", "datapack list available", "There are no more data packs available"),
            ("datapack", "execute", "datapack list enabled", "There are 1 data pack(s) enabled: vanilla"),
            ("datapack", "execute", 'datapack create "probe" "probe"',
             "Created new empty pack with name 'probe'"),
        )
        for entry, variant, command, reply in cases:
            with self.subTest(entry=entry, command=command):
                self.prepare_command(entry, variant, command)
                steps = self.case["steps"]
                if entry == "fill" and command.endswith(" destroy"):
                    index = steps.index(commands.DROP_SETUP)
                    self.assertEqual(steps[index - 1], {"join": "Probe"})
                    self.assertEqual(steps[index + 1], {"rcon": "time query gametime"})
                else:
                    self.assertNotIn(commands.DROP_SETUP, steps)
                action, = [step for step in steps if step.get("note") == "command"]
                self.assertEqual(action["rcon"], command)
                self.steps[self.index]["output"] = reply
                reads = self.read(self.case, self.owners, self.result)
                self.assertEqual(reads, {(self.row["id"], "live", 0): reply})

    def test_me_accepts_only_empty_reply_and_other_roots_require_a_reply(self):
        self.prepare_command("me", "execute", "me probe")
        self.steps[self.index]["output"] = ""
        self.assertEqual(self.read(self.case, self.owners, self.result),
                         {(self.row["id"], "live", 0): ""})
        self.steps[self.index]["output"] = "Unknown command"
        with self.assertRaises(ValueError):
            self.read(self.case, self.owners, self.result)
        self.prepare_command("tell", "redirect", "tell Probe probe")
        self.steps[self.index]["output"] = ""
        with self.assertRaisesRegex(ValueError, "vanilla rejected"):
            self.read(self.case, self.owners, self.result)

    def test_unsupported_new_root_forms_are_not_prepared(self):
        for entry, variant, command in (
                ("random", "execute", "random value 1..2"),
                ("random", "execute", "random roll 1..2"),
                ("datapack", "execute", 'datapack enable "probe"'),
                ("datapack", "execute", 'datapack disable "probe"')):
            self.row.update(entry=entry, variant=variant, id=f"command/{entry}/1/{variant}/{variant}")
            self.row["details"]["command"] = command
            with self.subTest(command=command), self.assertRaises(ValueError):
                parity_lab.prepare([self.row])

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
