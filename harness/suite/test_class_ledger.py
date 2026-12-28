import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from .class_ledger import DISPLAY, resolve_classes
from .parity_report import summarize


class ClassLedger(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "ledger.sqlite"
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("CREATE TABLE classes(name TEXT, owner TEXT, status TEXT)")
            db.executemany("INSERT INTO classes VALUES(?,?,?)", [
                (DISPLAY, "entities", "proven"),
                ("net.minecraft.server.commands.ExecuteCommand", "commands", "partial"),
                ("net.minecraft.commands.execution.tasks.ExecuteCommand", "commands", "ported"),
                ("a.Other", "animals", "partial"), ("b.Other", "blocks", "todo")])

    def test_inner_classes_share_a_declaration_without_receiving_port_credit(self):
        labels = ["BlockDisplay", "ItemDisplay", "TextDisplay", "ExecuteCommand"]
        plan = [{"id": label, "entry": label, "variant": "test", "class": label} for label in labels]
        before = self.path.read_bytes()
        result = summarize(plan, [], ledger=self.path)
        self.assertEqual(result["class"]["ExecuteCommand"]["declaration"], "net.minecraft.server.commands.ExecuteCommand")
        self.assertEqual(result["class"]["ItemDisplay"]["port_status"], "proven")
        self.assertEqual(result["class"]["ItemDisplay"]["status"], "fail")
        self.assertEqual(result["owners"]["entities"]["missing"], 3)
        self.assertEqual(result["declarations"][DISPLAY]["planned"], 3)
        self.assertEqual(result["total"]["passed"], 0)
        report = self.path.with_name("parity.json")
        report.write_text(json.dumps([plan[0] | {"status": "pass", "diffs": 0},
                                      plan[1] | {"status": "fail", "diffs": 2}]))
        mixed = summarize(plan, [report], ledger=self.path)
        self.assertEqual(mixed["declarations"][DISPLAY],
                         {"status": "fail", "planned": 3, "passed": 1, "failed": 1, "missing": 1})
        self.assertEqual(mixed["owners"]["entities"], mixed["declarations"][DISPLAY])
        self.assertEqual(self.path.read_bytes(), before)

    def test_ambiguous_unknown_and_missing_ledger_do_not_fall_back(self):
        for label in ("Other", "Nonexistent"):
            with self.assertRaises(ValueError):
                resolve_classes(self.path, [label])
        missing = self.path.with_name("missing.sqlite")
        with self.assertRaises(ValueError):
            resolve_classes(missing, ["ExecuteCommand"])
        self.assertFalse(missing.exists())
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("DELETE FROM classes WHERE name LIKE 'net.minecraft.server.%'")
        with self.assertRaises(ValueError):
            resolve_classes(self.path, ["ExecuteCommand"])
