"""Tests for the message board, against a temporary database and no agent sessions."""

import importlib.util
import io
import json
import sqlite3
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("board", HERE / "board.py")
board = importlib.util.module_from_spec(spec)
spec.loader.exec_module(board)


class BoardTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        leads = Path(self.tmp.name) / "leads.json"
        leads.write_text(json.dumps([
            {"title": "Coagulate lead: server runtime", "id": "s1", "worktree": "/x/worktrees/coagulate/server"},
            {"title": "Coagulate lead: entities and mobs", "id": "s2", "worktree": "/x/worktrees/coagulate/entities"},
        ]))
        self.woken = []
        for p in (mock.patch.object(board, "DB", Path(self.tmp.name) / "board.sqlite"),
                  mock.patch.object(board, "LEADS_JSON", leads),
                  mock.patch.object(board, "wake", lambda db, agent, *a: self.woken.append(agent))):
            p.start()
            self.addCleanup(p.stop)

    def run_board(self, *argv):
        out = io.StringIO()
        with mock.patch.object(sys, "argv", ["board", *argv]), redirect_stdout(out):
            board.main()
        return out.getvalue()

    def test_new_thread_reaches_channel_subscribers_not_author(self):
        self.run_board("--as", "entities", "post", "--channel", "server", "--subject", "unload hook", "--body", "please")
        self.assertIn("unload hook", self.run_board("--as", "server", "inbox"))
        self.assertIn("inbox empty", self.run_board("--as", "server", "inbox"))
        self.assertIn("inbox empty", self.run_board("--as", "entities", "inbox"))

    def test_author_is_subscribed_to_replies(self):
        self.run_board("--as", "entities", "post", "--channel", "server", "--subject", "q", "--body", "which file?")
        self.run_board("--as", "server", "reply", "1", "--body", "game.blood")
        self.assertIn("game.blood", self.run_board("--as", "entities", "inbox"))

    def test_notify_wakes_and_fills_inbox(self):
        self.run_board("--as", "server", "post", "--channel", "general", "--subject", "main moved", "--notify", "entities")
        self.assertEqual(self.woken, ["entities"])
        self.assertIn("main moved", self.run_board("--as", "entities", "inbox"))

    def test_silent_post_notifies_nobody(self):
        self.run_board("--as", "server", "post", "--channel", "general", "--subject", "log", "--silent")
        self.assertIn("inbox empty", self.run_board("--as", "entities", "inbox"))

    def test_unsubscribe_from_channel(self):
        self.run_board("--as", "entities", "unsubscribe", "--channel", "general")
        self.run_board("--as", "server", "post", "--channel", "general", "--subject", "noise")
        self.assertIn("inbox empty", self.run_board("--as", "entities", "inbox"))

    def test_request_id_stores_once_and_rejects_changes(self):
        self.run_board("--as", "server", "post", "--channel", "general", "--subject", "a", "--body", "x", "--request-id", "r1")
        self.run_board("--as", "server", "post", "--channel", "general", "--subject", "a", "--body", "x", "--request-id", "r1")
        db = sqlite3.connect(board.DB)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM posts").fetchone()[0], 1)
        with self.assertRaises(SystemExit):
            self.run_board("--as", "server", "post", "--channel", "general", "--subject", "a", "--body", "y", "--request-id", "r1")

    def test_unknown_channel_and_agent_are_refused(self):
        with self.assertRaises(SystemExit):
            self.run_board("--as", "server", "post", "--channel", "nowhere", "--subject", "x")
        with self.assertRaises(SystemExit):
            self.run_board("--as", "server", "post", "--channel", "general", "--subject", "x", "--notify", "nobody")

    def test_migrates_first_design(self):
        db = sqlite3.connect(board.DB)
        db.executescript("""
            CREATE TABLE messages (id INTEGER PRIMARY KEY, created REAL, sender TEXT, recipient TEXT, kind TEXT,
              subject TEXT, body TEXT, refs TEXT, reply_to INTEGER, status TEXT, closed_by TEXT, closed REAL);
            INSERT INTO messages VALUES (1, 1.0, 'entities', 'server', 'request', 'hook', 'please', '', NULL, 'open', NULL, NULL);
            INSERT INTO messages VALUES (2, 2.0, 'server', 'entities', 'note', 're', 'done', '', 1, 'open', NULL, NULL);
        """)
        db.commit()
        db.close()
        out = self.run_board("--as", "server", "read", "1")
        self.assertIn("[request] hook", out)
        self.assertIn("done", out)


if __name__ == "__main__":
    unittest.main()