"""Check Compose lock compatibility without starting Docker."""

import fcntl
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from harness import project_lock
from harness.diff import orchestrate


class ProjectLockTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {"XDG_STATE_HOME": str(self.root), "COAGULATE_LOCK_DIR": ""}))
        self.enterContext(patch.object(project_lock.sys, "stderr"))

    def test_shared_lock_matches_shell_and_existing_lab_paths(self):
        directory = self.root / "coagulate/locks"
        directory.mkdir(parents=True)
        for name in ("coagulate-harness-cycle", "coagulate-parity", "coagulate-blocks"):
            path = directory / f"compose-{name}.lock"
            with path.open("a") as shell:
                fcntl.flock(shell, fcntl.LOCK_EX | fcntl.LOCK_NB)
                self.assertIsNone(project_lock.lock_project(name))
            with project_lock.lock_project(name):
                owner = path.read_text()
                self.assertIsNone(orchestrate.lock_project(name))
                self.assertEqual(path.read_text(), owner)
            with orchestrate.lock_project(name):
                self.assertIsNone(project_lock.lock_project(name, directory))

    def test_override_and_invalid_project_names(self):
        with patch.dict(os.environ, {"COAGULATE_LOCK_DIR": str(self.root)}):
            with project_lock.lock_project("test-1", self.root):
                self.assertIsNone(orchestrate.lock_project("test-1"))
                with orchestrate.lock_project("test-2"):
                    self.assertTrue((self.root / "compose-test-2.lock").exists())
            for name in ("", "MixedCase", "-name", "bad/../name"):
                with self.assertRaises(ValueError):
                    project_lock.lock_project(name)

    def test_owner_write_failure_releases_lock_with_retained_traceback(self):
        path = self.root / "compose-test.lock"
        handle = path.open("a+")
        self.addCleanup(handle.close)
        with patch("builtins.open", return_value=handle), patch.object(handle, "write", side_effect=OSError("disk full")):
            try:
                project_lock.lock_project("test", self.root)
            except OSError as error:
                retained = error
            else:
                self.fail("Expected the owner write to fail")
        self.assertIsNotNone(retained.__traceback__)
        with project_lock.lock_project("test", self.root) as retry:
            self.assertTrue(handle.closed)
            self.assertFalse(retry.closed)
