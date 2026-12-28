"""Check RCON initialization in a clean lab export."""

from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from harness.diff import orchestrate


class LabSecretTest(unittest.TestCase):
    def test_compose_initializes_missing_or_empty_secret_once(self):
        for empty in (False, True):
            with self.subTest(empty=empty), tempfile.TemporaryDirectory() as root:
                path = Path(root) / ".secrets/rcon_password"
                if empty:
                    path.parent.mkdir()
                    path.touch()

                def invoke(*args, **kwargs):
                    self.assertEqual(path.parent.stat().st_mode & 0o777, 0o700)
                    self.assertEqual(path.stat().st_mode & 0o777, 0o644)
                    self.assertEqual(path.read_text(), "test-only")
                    return orchestrate.subprocess.CompletedProcess(args, 0)

                with (patch.object(orchestrate, "HARNESS", root),
                      patch.object(orchestrate.secrets, "token_urlsafe", return_value="test-only") as generate,
                      patch.object(orchestrate.subprocess, "run", side_effect=invoke)):
                    orchestrate.compose("build", "coagulate")
                    orchestrate.compose("--profile", "diff", "up")
                    generate.assert_called_once_with(32)

    def test_existing_secret_is_unchanged(self):
        with tempfile.TemporaryDirectory() as root, patch.object(orchestrate, "HARNESS", root):
            path = Path(root) / ".secrets/rcon_password"
            path.parent.mkdir(mode=0o700)
            path.write_text("existing-test-value")
            path.chmod(0o600)
            orchestrate.ensure_rcon_password()
            self.assertEqual(path.read_text(), "existing-test-value")
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
