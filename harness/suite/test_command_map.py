import unittest
from unittest.mock import patch

from . import command_map, parity_map


class CommandMap(unittest.TestCase):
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
