import unittest
from unittest.mock import patch

from . import command_map, command_syntax, parity_map


class CommandMap(unittest.TestCase):
    def test_parser_evidence_requires_a_result_for_each_exact_command(self):
        rows = [{"id": name, "entry": name, "details": {"command": name, "available": name == "list"}}
                for name in ("list", "publish")]
        (key, _, text), (disabled, _, _) = command_syntax.functions(rows)
        self.assertEqual(text, f"list\n/stop_here_{key}\n")
        marker = f"Unknown or invalid command '/stop_here_{key}' on line 2"
        error = "Whilst parsing command on line 1: Unknown or incomplete command. See below for error at position 0: <--[HERE]"
        success = f"Failed to load function check:{key}\n{marker}\n"
        failure = f"Failed to load function check:{disabled}\n{error}\n"
        self.assertEqual(command_syntax.check_log(failure + success, rows), 2)
        for log in (success, failure, success + failure * 2, success + error + failure,
                    success + failure.replace(error, "Whilst parsing command on line 1: Bad argument"),
                    success.replace(marker, error) + failure, success.replace(marker, "") + failure,
                    success + failure.replace(error, marker.replace(key, disabled))):
            with self.assertRaises(ValueError):
                command_syntax.check_log(log, rows)
        rows[0]["details"]["command"] = "list uuids"
        with self.assertRaises(ValueError):
            command_syntax.check_log(success + failure, rows)

    def test_parser_probe_must_be_one_command(self):
        for command in ("", "#comment", "$macro", "/list", "list\nstop", "list\\", " list"):
            with self.assertRaises(ValueError):
                list(command_syntax.functions([{"id": "bad", "details": {"command": command}}]))

    def test_argument_metadata_and_permissions_must_match(self):
        node = {"type": "argument", "argument": {"type": "minecraft:integer", "min": 1},
                "permissions": {"type": "minecraft:require",
                                "permission": {"type": "minecraft:command_level", "level": "gamemasters"}},
                "custom_suggestion": {"type": "minecraft:ask_server"}}
        source = ('const NODE_PROPERTIES: [str; 1] = [\n    r#"{"min":1}"#,\n]\n'
                  'const NODE_SUGGESTION: [str; 1] = [\n    r#"{"type":"minecraft:ask_server"}"#,\n]\n')
        command_map.check_metadata([node], [2], source)
        for changed in (source.replace("min", "max"), source.replace("ask_server", "unknown"), source + source):
            with self.assertRaises(ValueError):
                command_map.check_metadata([node], [2], changed)
        with self.assertRaises(ValueError):
            command_map.check_metadata([node], [0], source)
        with self.assertRaises(ValueError):
            command_map.permission({"type": "argument"})

    def test_redirects_must_match_the_report_and_missing_root_links(self):
        roots = {"teleport": 8, "execute": 20}
        for path, node, target in ((("tp",), {"redirect": ["teleport"]}, 8),
                                   (("execute", "run"), {}, 0), (("return", "run"), {}, 0),
                                   (("list",), {}, command_map.NO_REDIRECT)):
            command_map.check_redirect(path, node, target, roots)
            with self.assertRaises(ValueError):
                command_map.check_redirect(path, node, 20, roots)
        for invalid in ("teleport", ["unknown"], ["teleport", "location"]):
            with self.assertRaises(ValueError):
                command_map.check_redirect(("tp",), {"redirect": invalid}, 8, roots)

    def test_argument_bounds_and_unknown_types(self):
        for parser in ("integer", "double", "float", "time"):
            self.assertEqual(command_map.argument_value(parser, {"min": 5}, {}), "5")
            self.assertEqual(command_map.argument_value(parser, {"max": 0}, {}), "0")
        self.assertEqual(command_map.argument_value("resource", {"registry": "blocks"}, {"blocks": "stone"}), "stone")
        with self.assertRaises(ValueError):
            command_map.argument_value("unknown", {}, {})

    def test_disabled_commands_have_separate_results(self):
        paths = [(5, "execute", "test", "Test", {"available": True}),
                 (6, "redirect", "test", "Test", {"available": True}),
                 (7, "execute", "test", "Test", {"available": False})]
        with patch.object(command_map, "paths", return_value=paths):
            rows = list(parity_map.command_probes({}, command_map.VARIANTS))
            self.assertEqual([row["variant"] for row in rows], ["execute", "redirect", "unavailable"])
            self.assertEqual(list(parity_map.command_probes({}, ("execute",))), rows[:1])
            self.assertEqual(len({row["id"] for row in rows}), 3)

    @unittest.skipUnless((command_map.data_map.SOURCE / "commands/Commands.java").exists()
                         and (command_map.matrix.HARNESS.parent / "pkg/vanilla/command_data.blood").exists(),
                         "needs local reference and generated command tree")
    def test_generated_tree(self):
        rows = list(parity_map.probes("commands"))
        executable, redirects = command_map.matrix.generated_tables("command_data.blood", "NODE_EXECUTABLE", "NODE_REDIRECT")
        count = sum(executable) + sum(target != command_map.NO_REDIRECT for target in redirects)
        self.assertEqual(len(rows), count)
        self.assertEqual(len({row["id"] for row in rows}), count)
        self.assertEqual(len({row["details"]["command"] for row in rows}), count)
        self.assertTrue(all(row["details"]["isolated"] for row in rows))
        by_text = {row["details"]["command"]: row for row in rows}
        self.assertEqual(by_text["execute run list"]["variant"], "redirect")
        self.assertEqual(by_text["publish"]["variant"], "unavailable")
        self.assertEqual(by_text["tp Probe 8 65 8"]["class"], "TeleportCommand")
