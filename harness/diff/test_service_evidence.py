"""Keep stopped-service evidence without granting credit for a failed lane."""

import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from harness.diff import parity_lab as lab


class ServiceEvidenceTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.container = "a" * 64
        self.compose = self.enterContext(patch.object(lab.orchestrate, "compose"))
        self.compose.return_value.stdout = self.container.encode()
        self.enterContext(patch.object(subprocess, "run", side_effect=self.docker))
        self.inspect = subprocess.CompletedProcess([], 0, json.dumps({
            "container": self.container, "image": "sha256:" + "b" * 64,
            "state": {"Status": "exited", "Running": False, "ExitCode": 137, "OOMKilled": True,
                      "Health": {"Log": ["irrelevant"]}}}).encode())

    def docker(self, args, **options):
        self.assertEqual(args[-1], self.container)
        if args[1] == "container":
            return self.inspect
        self.assertEqual(args[1], "logs")
        options["stdout"].write(b"started\n")
        options["stderr"].write(b"fatal\n")
        return subprocess.CompletedProcess(args, 0)

    def test_directory_pack_launch_uses_host_owned_data_for_every_variant(self):
        for variant in ("load", "reload", "restart"):
            row = {"registry": "data_pack", "entry": "file/fixture", "variant": variant,
                   "details": {"files": {"fixture/test": "fixture"}}}
            with (self.subTest(variant=variant), TemporaryDirectory() as directory,
                  patch.object(lab, "prepare", return_value=({"name": "fixture", "steps": []}, {}, None)),
                  patch.object(lab.orchestrate, "lock_project"),
                  patch.object(lab.orchestrate, "run_locked", side_effect=RuntimeError("stop before startup")) as run):
                out = Path(directory) / "batch"
                lab.run([row], out)
                env = run.call_args.args[2]
                _, mounts, override = map(Path, env["COMPOSE_FILE"].split(":"))
                config = json.loads(mounts.read_text())["services"]
                self.assertIn(f'user: "{os.getuid()}:{os.getgid()}"', override.read_text())
                self.assertIn("tmpfs: !reset []", override.read_text())
                self.assertEqual((out / "data").stat().st_uid, os.getuid())
                for server in lab.orchestrate.SERVERS:
                    world = out / "worlds" / server
                    self.assertIn(f"{world}:/data/world", config[server]["volumes"])
                    self.assertEqual(world.stat().st_uid, os.getuid())
                    (world / "session.lock").touch(exist_ok=False)

    def test_exit_and_separate_streams(self):
        lab.capture_service(self.root, "coagulate", {})
        self.compose.assert_called_once_with("ps", "--all", "-q", "coagulate", capture=True, env={})
        state = json.loads((self.root / "service.json").read_text())["state"]
        self.assertEqual(state["ExitCode"], 137)
        self.assertIs(state["OOMKilled"], True)
        self.assertNotIn("Health", state)
        self.assertEqual((self.root / "service.stderr.log").read_bytes(), b"fatal\n")
        self.assertEqual((self.root / "service.stdout.log").read_bytes(), b"started\n")

    def test_inspect_failure_keeps_logs(self):
        self.inspect = subprocess.CompletedProcess([], 1, b"", b"inspect failed")
        lab.capture_service(self.root, "coagulate", {})
        self.assertFalse((self.root / "service.json").exists())
        self.assertEqual((self.root / "inspect-error.log").read_bytes(), b"inspect failed")
        self.assertEqual((self.root / "service.stderr.log").read_bytes(), b"fatal\n")

    def test_sample_shortens_only_final_shutdown_after_diagnostics(self):
        scenario = {"name": "debug", "steps": []}
        calls = []
        self.compose.side_effect = lambda *args, **kwargs: calls.append(args)
        with (patch.object(lab, "prepare", return_value=(scenario, {}, None)),
              patch.object(lab.orchestrate, "lock_project"),
              patch.object(lab.orchestrate, "run_locked", side_effect=RuntimeError("service stopped")),
              patch.object(lab, "capture_failures", side_effect=lambda *args: calls.append("diagnostics"))):
            lab.run([], self.root / "batch", project=lab.CYCLE_PROJECT + "-1")
        self.assertEqual(calls, [("build", "coagulate"), "diagnostics",
                                 ("--profile", "diff", "down", "-v", "--timeout", "5")])

    def test_runner_timeout_survives_a_second_timeout_at_shutdown(self):
        runner = subprocess.TimeoutExpired("runner", 20)
        cleanup = subprocess.TimeoutExpired("down", 120)
        self.compose.side_effect = [None, cleanup]
        with (patch.object(lab, "prepare", return_value=({"name": "demo", "steps": []}, {}, None)),
              patch.object(lab.orchestrate, "lock_project"),
              patch.object(lab.orchestrate, "run_locked", side_effect=runner),
              patch.object(lab, "capture_failures") as capture,
              self.assertRaises(lab.ShutdownError) as raised):
            lab.run([], self.root / "batch")
        self.assertIs(raised.exception.__cause__, cleanup)
        self.assertEqual(raised.exception.differences, [{"kind": "run", "error": str(runner)}])
        self.assertEqual(capture.call_args.args[2], raised.exception.differences)

    def test_failed_reset_does_not_inspect_previous_container(self):
        self.check_failed_reset(None)

    def test_only_current_startup_failure_has_diagnostics(self):
        self.check_failed_reset("coagulate")

    def check_failed_reset(self, current):
        def compose(*command, **options):
            if command[0] == "rm" and command[-1] != current:
                raise RuntimeError("reset failed")
            if command[0] == "up":
                self.assertEqual(command[-1], current)
                raise RuntimeError("startup failed")

        def observe(*args):
            raise ValueError("no observations")

        self.compose.side_effect = compose
        with (patch.object(lab, "prepare", return_value=({"name": "demo", "steps": []}, {}, observe)),
              patch.object(lab.orchestrate, "lock_project"),
              patch.object(lab.orchestrate.render, "render", return_value="test"),
              patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 1)),
              patch.object(lab, "comparison_differences", return_value=[{"kind": "run", "key": "startup"}]),
              patch.object(lab, "candidate_image_id", return_value=None) as inspect,
              patch.object(lab, "capture_service") as capture):
            _, differences, image = lab.run([{"registry": "item"}], self.root / "batch")
        self.assertEqual([c.args[2] for c in self.compose.call_args_list if c.args[0] == "rm"],
                         list(lab.orchestrate.SERVERS))
        self.assertEqual(inspect.call_count, int(current == "coagulate"))
        self.assertEqual([c.args[1] for c in capture.call_args_list], [current] if current else [])
        self.assertIsNone(image)
        self.assertTrue(differences)
        self.assertEqual(self.compose.call_args.args, ("--profile", "diff", "down", "-v"))

    def test_stop_before_image_check_still_tears_down(self):
        def stop(args, *_):
            args.current_services.update(lab.orchestrate.SERVERS)
            raise RuntimeError("service stopped")

        scenario = {"name": "debug", "steps": []}
        with (patch.object(lab, "prepare", return_value=(scenario, {}, None)),
              patch.object(lab.orchestrate, "lock_project"),
              patch.object(lab.orchestrate, "run_locked", side_effect=stop),
              patch.object(lab, "capture_service", side_effect=[OSError("no logs"), None]) as capture,
              patch.object(lab.sys, "stderr")):
            lanes, differences, image = lab.run([], self.root / "batch")
        self.assertEqual(lanes, {})
        self.assertIsNone(image)
        self.assertEqual(differences, [{"kind": "run", "error": "service stopped"}])
        self.assertEqual([call.args[1] for call in capture.call_args_list], list(lab.orchestrate.SERVERS))
        self.assertEqual(self.compose.call_args.args, ("--profile", "diff", "down", "-v"))
