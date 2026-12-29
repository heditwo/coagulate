import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import run_scenarios  # noqa: E402


class PlanTest(unittest.TestCase):
    def test_given_order_does_not_matter(self):
        _, ab = run_scenarios.plan(["x/a.txt", "x/b.txt"])
        _, ba = run_scenarios.plan(["x/b.txt", "x/a.txt"])
        self.assertEqual(ab, ["a", "b"])
        self.assertEqual(ba, ["a", "b"])

    def test_names_sort_by_scenario_name_not_by_folder(self):
        files, names = run_scenarios.plan(["x/b.txt", "y/a.txt"])
        self.assertEqual(names, ["a", "b"])
        self.assertEqual([os.path.basename(f) for f in files], ["a.txt", "b.txt"])

    def test_repeated_names_are_refused(self):
        with self.assertRaises(SystemExit):
            run_scenarios.plan(["x/a.txt", "x/b.txt", "x/a.txt"])
        with self.assertRaises(SystemExit):
            run_scenarios.plan(["x/a.txt", "y/a.txt"])


class StartRunTest(unittest.TestCase):
    def test_a_run_folder_is_never_reused(self):
        with tempfile.TemporaryDirectory() as out, mock.patch.object(run_scenarios.time, "strftime", return_value="20260101T000000Z"):
            run_dir = run_scenarios.start_run(out, ["a", "b"])
            with open(os.path.join(run_dir, "plan.txt")) as f:
                self.assertEqual(f.read(), "a\nb\n")
            with self.assertRaises(SystemExit):
                run_scenarios.start_run(out, ["a", "b"])


class LockProjectTest(unittest.TestCase):
    def test_a_second_run_of_the_same_project_waits_for_none(self):
        with tempfile.TemporaryDirectory() as d:
            first = run_scenarios.lock_project("coagulate-blocks", d)
            with self.assertRaises(SystemExit):
                run_scenarios.lock_project("coagulate-blocks", d)
            other = run_scenarios.lock_project("coagulate-blocks-2", d)
            other.close()
            first.close()
            run_scenarios.lock_project("coagulate-blocks", d).close()

    def test_a_concurrent_run_stops_before_its_check_while_the_first_holds_the_lock(self):
        with tempfile.TemporaryDirectory() as d:
            held = run_scenarios.lock_project("coagulate-blocks", d)
            real = run_scenarios.lock_project
            with mock.patch.object(run_scenarios, "lock_project", side_effect=lambda p: real(p, d)), \
                    mock.patch.object(run_scenarios, "check_project") as check, \
                    mock.patch.object(run_scenarios, "Lab") as lab, \
                    mock.patch.object(sys, "argv", ["run_scenarios.py", "--keep", "x/a.txt"]):
                with self.assertRaises(SystemExit):
                    run_scenarios.main()
                check.assert_not_called()
                lab.assert_not_called()
            held.close()


class LockReleaseTest(unittest.TestCase):
    def run_main_failing(self, d, **failures):
        real = run_scenarios.lock_project
        lab = mock.Mock()
        for step, error in failures.items():
            if step in ("up", "down", "wait_for_area"):
                getattr(lab, step).side_effect = error
        patches = [
            mock.patch.object(run_scenarios, "lock_project", side_effect=lambda p: real(p, d)),
            mock.patch.object(run_scenarios, "check_project", side_effect=failures.get("check_project")),
            mock.patch.object(run_scenarios, "start_run", side_effect=failures.get("start_run"), return_value=d),
            mock.patch.object(run_scenarios, "Lab", side_effect=failures.get("Lab"), return_value=lab),
            mock.patch.object(run_scenarios, "run_scenario"),
            mock.patch.object(sys, "argv", ["run_scenarios.py", "x/a.txt"]),
        ]
        for patch in patches:
            patch.start()
        kept = None
        try:
            run_scenarios.main()
        except BaseException as e:  # noqa: BLE001
            kept = e
        finally:
            for patch in patches:
                patch.stop()
        self.assertIsNotNone(kept)
        return kept

    def test_the_lock_is_free_after_any_failure_while_the_traceback_is_kept(self):
        for step in ["check_project", "start_run", "Lab", "up", "wait_for_area", "down"]:
            with tempfile.TemporaryDirectory() as d:
                kept = self.run_main_failing(d, **{step: RuntimeError(step)})
                self.assertIsNotNone(kept.__traceback__)
                again = run_scenarios.lock_project("coagulate-blocks", d)
                again.close()

    def test_the_lock_is_free_when_the_run_and_the_cleanup_both_fail(self):
        with tempfile.TemporaryDirectory() as d:
            kept = self.run_main_failing(d, wait_for_area=RuntimeError("area"), down=RuntimeError("down"))
            self.assertIsNotNone(kept.__traceback__)
            run_scenarios.lock_project("coagulate-blocks", d).close()


class SharedLockTest(unittest.TestCase):
    def test_the_harness_runner_and_this_runner_exclude_each_other(self):
        from harness.diff import orchestrate
        with tempfile.TemporaryDirectory() as d:
            for project in ["coagulate-blocks", "coagulate-parity", "coagulate-harness-cycle"]:
                harness_lock = orchestrate.lock_project(project, d)
                self.assertIsNotNone(harness_lock)
                with self.assertRaises(SystemExit):
                    run_scenarios.lock_project(project, d)
                harness_lock.close()
                ours = run_scenarios.lock_project(project, d)
                self.assertIsNone(orchestrate.lock_project(project, d))
                ours.close()


class CheckProjectTest(unittest.TestCase):
    def fake_docker(self, containers="", volumes=""):
        def run(args, check=True, env=None):
            out = containers if args[1] == "ps" else volumes
            return mock.Mock(stdout=out)
        return mock.patch.object(run_scenarios, "sh", side_effect=run)

    def test_the_reserved_lab_project_is_refused(self):
        with self.fake_docker(), self.assertRaises(SystemExit):
            run_scenarios.check_project("coagulate-lab")

    def test_a_project_with_containers_is_refused(self):
        with self.fake_docker(containers="abc123\n"), self.assertRaises(SystemExit):
            run_scenarios.check_project("coagulate-blocks")

    def test_a_project_with_a_kept_volume_is_refused(self):
        with self.fake_docker(volumes="coagulate-blocks_java-data\n"), self.assertRaises(SystemExit):
            run_scenarios.check_project("coagulate-blocks")

    def test_a_fresh_project_is_accepted(self):
        with self.fake_docker():
            run_scenarios.check_project("coagulate-blocks")

    def test_main_checks_the_project_before_any_compose_call(self):
        with self.fake_docker(containers="abc123\n"), tempfile.TemporaryDirectory() as d, \
                mock.patch.object(run_scenarios, "lock_project", side_effect=lambda p, real=run_scenarios.lock_project: real(p, d)), \
                mock.patch.object(run_scenarios, "Lab") as lab, \
                mock.patch.object(run_scenarios, "start_run") as start, \
                mock.patch.object(sys, "argv", ["run_scenarios.py", "--keep", "x/a.txt"]):
            with self.assertRaises(SystemExit):
                run_scenarios.main()
            lab.assert_not_called()
            start.assert_not_called()


if __name__ == "__main__":
    unittest.main()
