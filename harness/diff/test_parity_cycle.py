"""Check periodic reporting without starting the lab."""

from contextlib import redirect_stdout
import io
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest
from unittest.mock import patch

from harness.diff import parity_cycle as cycle


class MemoryTest(unittest.TestCase):
    def test_available_memory_is_not_free_memory_or_swap(self):
        with patch.object(Path, "read_text", return_value="MemFree: 123 kB\nMemAvailable:  456 kB\nSwapFree: 789 kB"):
            self.assertEqual(cycle.available_memory_kib(), 456)
        for text in ("MemFree: 100 kB", "MemAvailable: 1 MB", "MemAvailable: -1 kB"):
            with patch.object(Path, "read_text", return_value=text), self.assertRaises(ValueError):
                cycle.available_memory_kib()

    def test_pressure_clears_before_deadline(self):
        with (patch.object(cycle, "available_memory_kib", side_effect=[100, cycle.MIN_AVAILABLE_KIB]),
              patch.object(cycle, "time") as clock):
            clock.time.side_effect = [0, 0, 15, 15]
            self.assertTrue(cycle.ready_for_batch(60))
            clock.sleep.assert_called_once_with(15)

    def test_unreadable_memory_waits_for_a_valid_measurement(self):
        for error in (OSError("unavailable"), ValueError("invalid units")):
            with (self.subTest(error=error), patch.object(cycle, "time") as clock,
                  patch.object(cycle, "available_memory_kib", side_effect=[error, cycle.MIN_AVAILABLE_KIB])):
                clock.time.side_effect = [0, 0, 15, 15]
                self.assertTrue(cycle.ready_for_batch(60))
                clock.sleep.assert_called_once_with(15)

    def test_running_lanes_count_every_process(self):
        with TemporaryDirectory() as locks, patch.dict("os.environ", COAGULATE_LOCK_DIR=locks):
            self.assertEqual(cycle.running_lanes(), (0, 0))
            with cycle.lane_lock("coagulate-harness-smoke-1"), cycle.lane_lock("coagulate-harness-cycle-2"):
                self.assertEqual(cycle.running_lanes(), (2, 2))
                # Another process cannot take the admission lock while this one holds it, and does not block.
                first = cycle.try_admission()
                self.assertIsNotNone(first)
                self.assertIsNone(cycle.try_admission())
                first.close()
            self.assertEqual(cycle.running_lanes(), (0, 0))
            # A project whose shutdown failed stays counted until a cleanup brings it down.
            with cycle.lane_lock("coagulate-harness-cycle-1"):
                pass
            cycle.dirty_path("coagulate-harness-cycle-1").touch()
            self.assertEqual(cycle.running_lanes(), (1, 0))
            with patch.object(cycle.parity_lab, "finish_project"):
                cycle.finish_lane(None, "coagulate-harness-cycle-1")
            self.assertEqual(cycle.running_lanes(), (0, 0))

    def test_capacity_counts_young_lanes_and_a_machine_maximum(self):
        plenty = 20 * 1024**2
        with (patch.object(cycle, "available_memory_kib", return_value=plenty),
              patch.object(cycle.os, "getloadavg", return_value=(0, 0, 0))):
            self.assertIsNone(cycle.capacity_problem(lambda: (2, 2)))
            self.assertIn("at most", cycle.capacity_problem(lambda: (cycle.MAX_LANES, 0)))
        need = cycle.PARALLEL_AVAILABLE_KIB + 2 * cycle.YOUNG_LANE_KIB
        with (patch.object(cycle, "available_memory_kib", return_value=need - 1),
              patch.object(cycle.os, "getloadavg", return_value=(0, 0, 0))):
            self.assertIn("2 starting", cycle.capacity_problem(lambda: (2, 2)))
            self.assertIsNone(cycle.capacity_problem(lambda: (2, 0)))

    def test_memory_read_cannot_extend_deadline(self):
        # A lone lane starts with 3 GiB; beside running lanes it waits for 6 GiB.
        with (patch.object(cycle, "available_memory_kib", return_value=cycle.MIN_AVAILABLE_KIB),
              patch.object(cycle.time, "sleep"), patch.object(cycle.time, "time", side_effect=[0, 0, 0, 0, 5])):
            self.assertTrue(cycle.ready_for_batch(3, lambda: (0, 0)))
        with (patch.object(cycle, "available_memory_kib", return_value=cycle.MIN_AVAILABLE_KIB),
              patch.object(cycle.time, "sleep"), patch.object(cycle.time, "time", side_effect=[0, 0, 5, 5, 5])):
            self.assertFalse(cycle.ready_for_batch(3, lambda: (2, 0)))
        with (patch.object(cycle, "available_memory_kib", return_value=cycle.MIN_AVAILABLE_KIB),
              patch.object(cycle, "time") as clock):
            clock.time.side_effect = [1, 3]
            self.assertFalse(cycle.ready_for_batch(3))
            clock.sleep.assert_not_called()

    def test_pressure_exhausts_only_remaining_budget(self):
        with (patch.object(cycle, "available_memory_kib", return_value=0) as memory,
              patch.object(cycle, "time") as clock):
            clock.time.side_effect = [20, 21, 23]
            self.assertFalse(cycle.ready_for_batch(23))
            clock.sleep.assert_called_once_with(2)
            memory.assert_called_once()


class CycleTest(unittest.TestCase):
    def test_cell_score_splits_multiset_union_by_probe_count(self):
        from harness.diff import canon, compare_runs

        def trace(values):
            return canon.Canonical([canon.Event(0, "s2c", "play", "demo", {"x": x, "y": x}, i)
                                    for i, x in enumerate(values)])

        counts = compare_runs.CellCounts()
        diffs = compare_runs.compare_traces("demo", "bot", trace([1, 1]), trace([1, 2]), [], counts=counts)
        report = {"scenarios": [{"cells": counts.report(diffs)}]}
        (self.root / "report.json").write_text(json.dumps(report))
        owners = {"A": {"owner": "one"}, "B": {"owner": "two"}}
        with patch.object(cycle.parity_cells.class_ledger, "resolve_classes", return_value=owners):
            batch = cycle.parity_cells.batch_counts(self.root)
            score = cycle.parity_cells.summarize([(["A", "A", "B"], batch)], self.root)
        cycle.parity_cells.validate(score, 3)
        self.assertEqual((score["compared"], score["matching"]), (3, 1))
        self.assertEqual(score["areas"]["one"]["matching"], 2 / 3)

    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        binary = root / "coagulate/bin/coagulate"
        binary.parent.mkdir(parents=True)
        binary.write_bytes(b"test")
        self.enterContext(patch.dict(cycle.os.environ, COAGULATE_LOCK_DIR=str(root / "locks")))
        self.enterContext(patch.object(cycle, "available_memory_kib", return_value=64 * 1024**2))
        self.enterContext(patch.object(cycle.os, "getloadavg", return_value=(0, 0, 0)))
        self.enterContext(patch.object(cycle.parity_lab.orchestrate, "lock_project"))
        self.enterContext(patch.object(cycle.parity_lab, "finish_project"))
        self.enterContext(patch.object(cycle.parity_lab.orchestrate, "HARNESS", str(root)))
        self.enterContext(patch.object(cycle.shutil, "disk_usage", return_value=type("Disk", (), {"free": 2**40})))
        self.root = root

    def test_parallel_workers_replay_the_same_smoke_sample(self):
        from threading import Barrier

        rows = [{"group": "items", "registry": "item", "id": str(i), "entry": str(i), "variant": "air",
                 "class": "Item", "pos": [0, 0, 0], "details": {"ticks": [0]}} for i in range(10)]
        cycle.os.environ.update(COAGULATE_CYCLE_PROJECT_PREFIX="smoke", COAGULATE_CYCLE_SEED="42",
                                COAGULATE_CYCLE_SIZE="6", COAGULATE_CYCLE_ALLOCATION="equal")

        def run(probes, folder, *, project, build, **options):
            if build:
                barrier.wait()
            folder.mkdir()
            lane = {(probes[0]["id"], "live", 0): "ok"}
            return {"java-ref": lane, "coagulate": lane}, [], "sha256:" + "a" * 64

        for n in (1, 3):
            cycle.os.environ["COAGULATE_CYCLE_WORKERS"] = str(n)
            barrier = Barrier(n, timeout=5)
            with (patch.object(cycle.parity_report, "all_probes", return_value=rows),
                  patch.object(cycle.parity_lab, "run", side_effect=run), patch.object(cycle, "verify_binary") as verify):
                cycle.run(self.root / str(n), "12345678", float("inf"))
            self.assertEqual(verify.call_count, n)
            rows.reverse()
        for name in ("selection.json", "schedule.json", "sample.json"):
            self.assertEqual((self.root / "1" / name).read_bytes(), (self.root / "3" / name).read_bytes())

    def test_unsafe_trace_root_stops_before_sampling(self):
        out = self.root / ".cache/coagulate/parity/cycles/run/results"
        with patch.object(Path, "home", return_value=self.root), patch.object(cycle.parity_report, "all_probes") as draw:
            with self.assertRaisesRegex(ValueError, "cache sync"):
                cycle.run(out, "12345678", float("inf"))
            draw.assert_not_called()
        self.assertFalse(out.exists())

    def test_candidate_checks_respect_the_remaining_budget(self):
        lab = cycle.parity_lab
        image = "sha256:" + "a" * 64
        with (patch.object(lab.orchestrate, "compose") as compose,
              patch.object(cycle.subprocess, "check_output") as check,
              patch.object(cycle.time, "time", return_value=100)):
            compose.return_value.stdout = b"b" * 64
            for deadline, limits in ((None, [15, 60]), ("130", [15, 30]), ("100.5", [0.5, 0.5])):
                with self.subTest(deadline=deadline):
                    if deadline is None:
                        cycle.os.environ.pop("COAGULATE_CYCLE_DEADLINE", None)
                    else:
                        cycle.os.environ["COAGULATE_CYCLE_DEADLINE"] = deadline
                    check.reset_mock()
                    check.side_effect = [image, "digest  /usr/local/bin/coagulate"]
                    self.assertEqual(lab.candidate_image_id(dict(cycle.os.environ)), image)
                    cycle.verify_binary(image, "digest")
                    self.assertEqual([call.kwargs["timeout"] for call in check.call_args_list], limits)
            check.reset_mock()
            cycle.os.environ["COAGULATE_CYCLE_DEADLINE"] = "100"
            with self.assertRaisesRegex(TimeoutError, "sampling deadline"):
                lab.candidate_image_id(dict(cycle.os.environ))
            with self.assertRaisesRegex(TimeoutError, "sampling deadline"):
                cycle.verify_binary(image, "digest")
            check.assert_not_called()

    def test_only_current_verified_batches_count(self):
        def row(key, group):
            return {"group": group, "registry": "block", "id": key, "entry": key,
                    "variant": "debug", "class": "Block", "pos": [0, 0, 0], "details": {"ticks": [0]}}

        plan = [row("a", "blocks"), row("unrun", "portals")]
        image = "sha256:" + "a" * 64

        def run(probes, folder, **options):
            folder.mkdir()
            lane = {("a", "live", 0): "stone"}
            return {"java-ref": lane, "coagulate": lane}, [], image

        out = self.root / "results"
        self.enterContext(patch.object(cycle.parity_report, "all_probes", return_value=plan))
        self.enterContext(patch.object(cycle.parity_lab, "run", side_effect=run))
        with patch.object(cycle, "verify_binary", side_effect=ValueError("wrong binary")):
            with self.assertRaisesRegex(RuntimeError, "no candidate evidence"):
                cycle.run(out, "12345678", float("inf"))
        self.assertFalse((out / "latest.json").exists())
        self.assertEqual(set(json.loads((out / "unsupported.json").read_text())), {"unrun"})
        self.assertEqual(json.loads((out / "missing.json").read_text()),
                         {"a": {"reason": "batch_error", "batch": 0}, "unrun": {"reason": "unsupported"}})
        with (patch.object(cycle, "verify_binary"),
              patch.object(cycle.parity_lab, "run", side_effect=lambda probes, folder, **options: (folder.mkdir() or {}, [], image)),
              self.assertRaisesRegex(RuntimeError, "no candidate evidence")):
            cycle.run(out.with_name("missing"), "12345678", float("inf"))
        out = out.with_name("retry")
        with (patch.object(cycle, "verify_binary") as verify,
              patch.object(cycle.parity_report, "outcomes", wraps=cycle.parity_report.outcomes) as outcomes):
            cycle.run(out, "12345678", float("inf"))
            verify.assert_called_once()
            outcomes.assert_called_once()
        data = json.loads((out / "latest.json").read_text())
        self.assertEqual(data["sample_sha256"], cycle.parity_sample.sample_digest(
            json.loads((out / "sample.json").read_text())))
        self.assertEqual(data["commit"], "12345678")
        self.assertEqual(data["candidate_sha256"], cycle.hashlib.sha256(b"test").hexdigest())
        self.assertEqual((data["unsupported"], data["verified_rows"], data["stop_reason"]), (1, 1, "queues_exhausted"))
        self.assertEqual(data["missing_by_reason"],
                         dict(unsupported=1, batch_error=0, unstarted=0, incomplete_evidence=0))
        self.assertEqual(json.loads((out / "missing.json").read_text()), {"unrun": {"reason": "unsupported"}})
        self.assertEqual([data[k] for k in ("sampled", "passed", "failed", "missing")], [2, 1, 1, 1])
        self.assertEqual(data["groups"]["portals"], {"population": 1, "sampled": 1, "passed": 0, "failed": 1, "missing": 1})

    def test_timed_layout_keeps_original_selection_and_replays_execution_positions(self):
        names = {i: f"test:{i}" for i in range(26)}
        rows = [{"group": "blocks", "registry": "block", "id": f"block/{i}/random_tick", "class": "Block",
                 "entry": name, "variant": "random_tick", "pos": [8 + 16 * (i // 6), 65, 8 + 16 * (i % 6)],
                 "details": {"state_id": i, "state": name, "ticks": [0, 1, 4, 20], "seed": 123456789, "client": True}}
                for i, name in names.items()]
        original = {row["id"]: row["pos"].copy() for row in rows}
        out = self.root / "results"

        def run(probes, folder, *, compact, **options):
            self.assertTrue(compact)
            folder.mkdir()
            lane = {key: p["entry"] for p in probes for key in cycle.parity_map.planned_reads(p)}
            return {"java-ref": lane, "coagulate": lane}, [], "sha256:" + "a" * 64

        with (patch.object(cycle.parity_report, "all_probes", return_value=rows),
              patch("harness.joinkit.decoders.blocks_report", return_value={"names": names}),
              patch.object(cycle.parity_lab, "run", side_effect=run), patch.object(cycle, "verify_binary")):
            cycle.run(out, "12345678", float("inf"))
            with self.assertRaisesRegex(ValueError, "wrong block pad"):
                cycle.parity_lab.validate_block_inputs([rows[1] | {"pos": [8, 65, 8]}], "random_tick")
        selected = json.loads((out / "selection.json").read_text())["probes"]
        self.assertEqual({p["id"]: p["pos"] for p in selected}, original)
        self.assertEqual(json.loads((out / "latest.json").read_text())["passed"], 26)
        for number, batch in enumerate((selected[:25], selected[25:])):
            placed = cycle.block_pads.compact_batch(batch)
            layout = json.loads((out / f"{number:04d}-layout.json").read_text())
            self.assertEqual(layout, [{"id": p["id"], "pos": p["pos"]} for p in placed])
            replay = json.loads((out / f"{number:04d}/parity.json").read_text())
            self.assertEqual([p["pos"] for p in replay], [p["pos"] for p in placed])

    def test_invalid_schedule_stops_before_starting_the_lab(self):
        rows = [{"group": "items", "id": key, "variant": "air", "details": {"ticks": [0]}} for key in ("a", "b")]

        def changed(plan, *args, **kwargs):
            plan[0]["details"]["ticks"][0] = False
            return {"items/air": [[{k: v for k, v in p.items() if k != "group"}] for p in plan]}

        with (patch.object(cycle.parity_report, "all_probes", return_value=rows),
              patch.object(cycle.parity_schedule, "queues", side_effect=changed),
              patch.object(cycle.parity_lab, "run") as lab,
              self.assertRaisesRegex(ValueError, "changed scheduled probe")):
            cycle.run(self.root / "results", "12345678", float("inf"))
        lab.assert_not_called()
        self.assertIs(type(rows[0]["details"]["ticks"][0]), int)

    def test_deadline_during_disk_check_leaves_batch_unstarted(self):
        cycle.os.environ["COAGULATE_CYCLE_WORKERS"] = "1"
        rows = [{"group": "items", "registry": "item", "id": key, "entry": key,
                 "variant": "air", "class": "Item", "pos": [0, 0, 0], "details": {"ticks": [0]}}
                for key in ("a", "b")]
        out = self.root / "results"
        with (patch.object(cycle.parity_report, "all_probes", return_value=rows),
              patch.object(cycle.parity_lab, "run") as lab,
              patch.object(cycle, "verify_binary"),
              patch.object(cycle, "time") as clock):
            clock.time.return_value = 1

            disk = cycle.shutil.disk_usage.return_value

            def disk_usage(path):
                if lab.called:
                    clock.time.return_value = 3
                return disk

            def run(probes, folder, **options):
                folder.mkdir()
                lane = {(probes[0]["id"], "live", 0): "stone"}
                return {"java-ref": lane, "coagulate": lane}, [], "sha256:" + "a" * 64

            lab.side_effect = run
            cycle.shutil.disk_usage.side_effect = disk_usage
            cycle.run(out, "12345678", 3)
            lab.assert_called_once()
        data = json.loads((out / "latest.json").read_text())
        self.assertEqual(data["stop_reason"], "deadline")
        self.assertEqual(data["missing_by_reason"]["unstarted"], 1)
        self.assertFalse((out / "0001").exists())

    def test_deadline_separates_unstarted_from_incomplete_evidence(self):
        cycle.os.environ["COAGULATE_CYCLE_WORKERS"] = "1"
        rows = [{"group": "items", "registry": "item", "id": key, "entry": key,
                 "variant": "air", "class": "Item", "pos": [0, 0, 0], "details": {"ticks": [0]}}
                for key in ("a", "b", "c")]
        out = self.root / "results"

        def run(probes, folder, **options):
            folder.mkdir()
            lane = {(probes[0]["id"], "live", 0): "stone"}
            lanes = {"java-ref": lane, "coagulate": lane} if folder.name == "0000" else {}
            return lanes, [], "sha256:" + "a" * 64

        with (patch.object(cycle.parity_report, "all_probes", return_value=rows),
              patch.object(cycle.parity_lab, "run", side_effect=run),
              patch.object(cycle, "verify_binary"),
              # Each started batch reads the memory twice: while waiting and again under the admission lock.
              patch.object(cycle, "available_memory_kib", side_effect=[cycle.MIN_AVAILABLE_KIB] * 4 + [OSError()]),
              patch.object(cycle, "time") as clock):
            clock.time.side_effect = [1, 1, 1, 2, 2, 2, 2.5, 2.5, 3]
            cycle.run(out, "12345678", 3)
            clock.sleep.assert_called_once_with(0.5)
        data = json.loads((out / "latest.json").read_text())
        self.assertEqual(data["stop_reason"], "deadline")
        self.assertEqual(data["cycle_id"], out.parent.name)
        selected = json.loads((out / "selection.json").read_text())["probes"]
        self.assertEqual(json.loads((out / "schedule.json").read_text()),
                         [{"queue": "items/air", "index": i, "probes": [p["id"]]} for i, p in enumerate(selected)])
        self.assertEqual(data["missing_by_reason"],
                         dict(unsupported=0, batch_error=0, unstarted=1, incomplete_evidence=1))
        self.assertEqual(json.loads((out / "missing.json").read_text()),
                         {selected[1]["id"]: {"reason": "incomplete_evidence", "batch": 1,
                                              "missing_reads_by_server": {"java-ref": [["live", 0]],
                                                                          "coagulate": [["live", 0]]},
                                              "batch_run_error_indices": [0, 1]},
                          selected[2]["id"]: {"reason": "unstarted", "batch": 2}})

    def test_missing_index_keeps_server_and_probe_attribution(self):
        report = {"parity": [{"id": key, "status": "missing"} for key in ("a", "b", "c")],
                  "differences": [{"kind": "expect"}, {"kind": "run"}],
                  "missing_reads_by_server": {"java-ref": [("a", "live", 4), ("a", "live", 20)],
                                              "unknown": [("b", "save", 0)]}}
        details = cycle.incomplete_evidence(report)
        self.assertEqual(details["a"]["missing_reads_by_server"], {"java-ref": [["live", 4], ["live", 20]]})
        self.assertEqual(details["b"]["missing_reads_by_server"], {"unknown": [["save", 0]]})
        self.assertEqual(details["c"]["missing_reads_by_server"], {})
        for detail in details.values():
            self.assertEqual(detail["batch_run_error_indices"], [1])
        report["differences"].pop()
        self.assertNotIn("batch_run_error_indices", cycle.incomplete_evidence(report)["a"])

    def test_missing_index_distinguishes_probe_errors_from_shared_errors(self):
        report = {"parity": [{"id": key, "status": "missing"} for key in ("a", "b", "c")],
                  "missing_reads_by_server": {"java-ref": [], "coagulate": []},
                  "differences": [{"kind": "run", "server": "java-ref"},
                                  {"kind": "world", "probe_id": "a"},
                                  {"kind": "run", "probe_id": "a", "server": "coagulate"},
                                  {"kind": "run", "probe_id": "b"},
                                  {"kind": "run", "probe_id": "a", "server": "java-ref"},
                                  {"kind": "run", "probe_id": "a", "server": "coagulate"}]}
        details = cycle.incomplete_evidence(report)
        self.assertEqual(details["a"]["probe_run_errors_by_server"], {"coagulate": [2, 5], "java-ref": [4]})
        self.assertEqual(details["b"]["probe_run_errors_by_server"], {"unknown": [3]})
        self.assertNotIn("probe_run_errors_by_server", details["c"])
        for detail in details.values():
            self.assertEqual(detail["batch_run_error_indices"], [0, 2, 3, 4, 5])
            self.assertEqual(detail["missing_reads_by_server"], {})

    def test_missing_index_links_failed_verification_to_saved_batch(self):
        rows = [{"group": "items", "registry": "item", "id": key, "entry": key,
                 "variant": "air", "class": "Item", "pos": [0, 0, 0], "details": {"ticks": [0]}}
                for key in ("control", "affected")]
        out = self.root / "results"
        error = {"kind": "run", "server": "coagulate", "phase": "live",
                 "probe_id": "affected", "error": "saved value differs from final read"}

        def run(probes, folder, **options):
            folder.mkdir()
            key = probes[0]["id"]
            lane = {(key, "live", 0): "ok"}
            differences = [{"kind": "world"}, error] if key == "affected" else []
            return {"java-ref": lane, "coagulate": lane}, differences, "sha256:" + "a" * 64

        with (patch.object(cycle.parity_report, "all_probes", return_value=rows),
              patch.object(cycle.parity_lab, "run", side_effect=run), patch.object(cycle, "verify_binary")):
            cycle.run(out, "12345678", float("inf"))
        missing = json.loads((out / "missing.json").read_text())
        self.assertEqual(set(missing), {"affected"})
        detail = missing["affected"]
        self.assertEqual(detail["missing_reads_by_server"], {})
        self.assertEqual(detail["probe_run_errors_by_server"], {"coagulate": [1]})
        index, = detail["probe_run_errors_by_server"]["coagulate"]
        batch = json.loads((out / f"{detail['batch']:04d}/batch.json").read_text())
        self.assertEqual(batch["differences"][index], error)
        sample = json.loads((out / "sample.json").read_text())
        self.assertEqual({r["id"]: r["status"] for r in sample}, {"control": "pass", "affected": "missing"})

    def test_image_timeout_keeps_comparison_and_lane_errors_after_shutdown(self):
        lab = cycle.parity_lab
        row = {"group": "items", "registry": "item", "id": "a", "variant": "air"}
        case = {"name": "demo", "steps": []}
        for failure in (None, cycle.subprocess.TimeoutExpired("down", 120)):
            out = self.root / type(failure).__name__
            timeout = cycle.subprocess.TimeoutExpired("inspect", 15)
            differences = [{"kind": "run", "key": "coagulate/error", "detail": "connection closed"}]
            with (self.subTest(failure=failure),
                  patch.object(cycle.parity_report, "all_probes", return_value=[row]),
                  patch.object(lab, "prepare", return_value=(case, {}, None)),
                  patch.object(lab.orchestrate, "lock_project"),
                  patch.object(lab.orchestrate, "compose", side_effect=[None, failure]),
                  patch.object(lab.orchestrate, "run_locked",
                               side_effect=lambda args, *_: args.current_services.update(lab.orchestrate.SERVERS) or 1),
                  patch.object(lab, "comparison_differences", return_value=differences),
                  patch.object(lab, "candidate_image_id", side_effect=timeout),
                  patch.object(lab, "capture_failures") as capture,
                  self.assertRaisesRegex(RuntimeError, "no candidate evidence")):
                cycle.run(out, "12345678", float("inf"))
            record = json.loads((out / "0000-error.json").read_text())
            self.assertEqual(record["run_errors"], cycle.run_errors(capture.call_args.args[2]))
            self.assertEqual(len(record["run_errors"]), 4)
            self.assertEqual(record["run_errors"][-1], {"error": str(timeout)})
            self.assertEqual(record["type"], "ShutdownError" if failure else "TimeoutExpired")
            self.assertEqual(record["error"], str(failure or timeout))
            self.assertFalse((out / "latest.json").exists())
            self.assertFalse((out / "sample.json").exists())

    def test_shutdown_failure_preserves_earlier_run_errors(self):
        lab = cycle.parity_lab
        row = {"group": "items", "registry": "item", "id": "a", "variant": "air"}
        case = {"name": "demo", "steps": []}
        for failure in (None, RuntimeError("compose down failed"), cycle.subprocess.TimeoutExpired("down", 120)):
            out = self.root / type(failure).__name__
            with (self.subTest(failure=failure),
                  patch.object(cycle.parity_report, "all_probes", return_value=[row]),
                  patch.object(lab, "prepare", return_value=(case, {}, None)),
                  patch.object(lab.orchestrate, "lock_project"),
                  patch.object(lab.orchestrate, "compose", side_effect=[None, failure]),
                  patch.object(lab.orchestrate, "run_locked", side_effect=RuntimeError("RCON connection closed")),
                  patch.object(lab, "capture_failures") as capture,
                  self.assertRaisesRegex(RuntimeError, "no candidate evidence")):
                cycle.run(out, "12345678", float("inf"))
            capture.assert_called_once()
            record = json.loads((out / "0000-error.json").read_text())
            self.assertEqual(record["run_errors"], [{"error": "RCON connection closed"}])
            self.assertEqual(record["error"], str(failure) if failure else "no running candidate image")
            self.assertFalse((out / "latest.json").exists())

    def test_stopped_candidate_keeps_run_errors_without_scoring_or_reusing_them(self):
        rows = [{"group": "items", "registry": "item", "id": key, "entry": key,
                 "variant": "air", "class": "Item", "pos": [0, 0, 0], "details": {"ticks": [0]}}
                for key in ("a", "b", "c")]
        errors = [{"server": "coagulate", "key": "coagulate/error", "detail": "RCON connection closed"},
                  {"server": "coagulate", "key": "coagulate/plan", "detail": "169 planned steps did not run"},
                  {"error": "expected one running candidate container"}]

        def run(probes, folder, **options):
            folder.mkdir()
            lane = {(probes[0]["id"], "live", 0): "stone"}
            lanes = {"java-ref": lane, "coagulate": lane}
            if folder.name == "0000":
                diffs = [dict(error, kind="run") for error in errors]
                return lanes, diffs + [{"kind": "world", "key": "chunks"}], None
            if folder.name == "0001":
                raise ValueError("setup failed")
            return lanes, [], "sha256:" + "a" * 64

        out = self.root / "results"
        with (patch.object(cycle.parity_report, "all_probes", return_value=rows),
              patch.object(cycle.parity_lab, "run", side_effect=run), patch.object(cycle, "verify_binary")):
            cycle.run(out, "12345678", float("inf"))
        first = json.loads((out / "0000-error.json").read_text())
        self.assertEqual(first["error"], "no running candidate image")
        self.assertEqual(first["run_errors"], errors)
        self.assertEqual(json.loads((out / "0001-error.json").read_text())["run_errors"], [])
        self.assertFalse((out / "0000/batch.json").exists())
        self.assertEqual([row["status"] for row in json.loads((out / "sample.json").read_text())],
                         ["missing", "missing", "pass"])

    def test_runner_changes_do_not_change_expected_inputs_or_error_ids(self):
        rows = [{"group": "items", "registry": "item", "id": key, "entry": key,
                 "variant": "air", "class": "Item", "pos": [0, 0, 0], "details": {"ticks": [0]}}
                for key in ("pos", "entry", "id", "details", "control")]
        out = self.root / "results"

        def run(probes, folder, **options):
            folder.mkdir()
            probe = probes[0]
            key = probe["id"]
            if key == "pos":
                probe["pos"][0] = 16
            elif key == "details":
                probe["details"]["ticks"][0] = False
            elif key != "control":
                probe[key] = "changed"
            lane = {(probe["id"], "live", 0): "ok"}
            return {"java-ref": lane, "coagulate": lane}, [], "sha256:" + "a" * 64

        with (patch.object(cycle.parity_report, "all_probes", return_value=rows),
              patch.object(cycle.parity_lab, "run", side_effect=run), patch.object(cycle, "verify_binary")):
            cycle.run(out, "12345678", float("inf"))
        missing = json.loads((out / "missing.json").read_text())
        self.assertEqual(set(missing), {"pos", "entry", "id", "details"})
        for key, info in missing.items():
            self.assertEqual(info["reason"], "batch_error")
            error = json.loads((out / f"{info['batch']:04d}-error.json").read_text())
            self.assertEqual(error["probes"], [key])
            self.assertEqual(error["error"], "Runner changed the probe roster")
        self.assertEqual([json.loads(p.read_text())[0]["id"] for p in out.rglob("parity.json")], ["control"])
        self.assertEqual(json.loads((out / "latest.json").read_text())["passed"], 1)

    def test_interrupted_batch_publication_keeps_only_diagnostics(self):
        original = Path.replace
        image = "sha256:" + "a" * 64
        rows = [{"group": "items", "registry": "item", "id": "a", "entry": "a", "variant": "air",
                 "class": "Item", "pos": [0, 0, 0], "details": {"ticks": [0]}}]
        lane = {("a", "live", 0): "ok"}
        report = cycle.parity_map.batch_report(rows, {"java-ref": lane, "coagulate": lane}, [])
        report["candidate_image_id"] = image
        for name, after in (("parity.json", False), ("batch.json", False),
                            ("parity.json", True), ("batch.json", True)):
            folder = self.root / name / str(after) / "0000"
            folder.mkdir(parents=True)

            def interrupt(source, target):
                if target == folder / name:
                    if after:
                        original(source, target)
                    raise OSError("interrupted publication")
                return original(source, target)

            with self.subTest(name=name, after=after):
                with patch.object(Path, "replace", interrupt), self.assertRaisesRegex(OSError, "interrupted publication"):
                    cycle.write_checked_batch(folder, report, rows, image)
                self.assertEqual({p.name for p in folder.iterdir()}, {"rejected-batch.json", "rejected-parity.json"})
                self.assertEqual(json.loads((folder / "rejected-batch.json").read_text()), report)
                self.assertEqual(json.loads((folder / "rejected-parity.json").read_text()), report["parity"])

    def test_rejected_evidence_survives_failed_recovery_renames(self):
        original = Path.replace
        report = {"parity": [{"id": "example"}]}
        for name in ("batch.json", "parity.json"):
            for after in (False, True):
                for mask in range(1, 4):
                    with self.subTest(name=name, after=after, mask=mask):
                        folder = self.root / name / str(after) / str(mask)
                        folder.mkdir(parents=True)
                        failed = {f"rejected-{kind}.json" for bit, kind in ((1, "batch"), (2, "parity")) if mask & bit}

                        def interrupt(source, target):
                            if target == folder / name:
                                if after:
                                    original(source, target)
                                raise OSError("publication failed")
                            if target.name in failed:
                                raise PermissionError("recovery failed")
                            return original(source, target)

                        with (patch.object(cycle.batch_reads, "check_roster"), patch.object(Path, "replace", interrupt),
                              self.assertRaisesRegex(OSError, "^publication failed$") as caught):
                            cycle.write_checked_batch(folder, report, [], "image")
                        self.assertEqual(len(caught.exception.__notes__), len(failed))
                        self.assertEqual({p.name for p in folder.iterdir()}, {"rejected-batch.json", "rejected-parity.json"})
                        self.assertEqual(json.loads((folder / "rejected-batch.json").read_text()), report)
                        self.assertEqual(json.loads((folder / "rejected-parity.json").read_text()), report["parity"])

    def test_failed_rename_and_link_keep_evidence_outside_results(self):
        original = Path.replace
        report = {"parity": [{"id": "example"}]}
        for name in ("batch.json", "parity.json"):
            for after in (False, True):
                with self.subTest(name=name, after=after):
                    base = self.root / "link" / name / str(after)
                    folder = base / "results" / "0000"
                    folder.mkdir(parents=True)

                    def interrupt(source, target):
                        if target == folder / name:
                            if after:
                                original(source, target)
                            raise OSError("publication failed")
                        if target.name.startswith("rejected-"):
                            raise PermissionError("recovery failed")
                        return original(source, target)

                    with (patch.object(cycle.batch_reads, "check_roster"), patch.object(Path, "replace", interrupt),
                          patch.object(Path, "hardlink_to", side_effect=PermissionError("no links")),
                          self.assertRaisesRegex(OSError, "^publication failed$")):
                        cycle.write_checked_batch(folder, report, [], "image")
                    self.assertFalse((folder / "parity.json").exists())
                    kept = {p.name for d in base.glob(".pending-batch-*") for p in d.iterdir()}
                    published = {p.name for p in folder.iterdir()}
                    self.assertTrue({"batch.json", "rejected-batch.json"} & (kept | published))
                    self.assertEqual(list((base / "results").glob(".pending-batch-*")), [])

    def test_cleanup_errors_never_replace_the_outcome(self):
        report = {"parity": [{"id": "example"}]}
        folder = self.root / "clean" / "results" / "0000"
        folder.mkdir(parents=True)
        with (patch.object(cycle.batch_reads, "check_roster"),
              patch.object(cycle.shutil, "rmtree", side_effect=OSError("busy")), redirect_stdout(io.StringIO())):
            cycle.write_checked_batch(folder, report, [], "image")
        self.assertEqual({p.name for p in folder.iterdir()}, {"batch.json", "parity.json"})
        folder = self.root / "reject" / "results" / "0000"
        folder.mkdir(parents=True)
        with (patch.object(cycle.batch_reads, "check_roster", side_effect=ValueError("roster")),
              patch.object(Path, "rmdir", side_effect=OSError("busy")),
              self.assertRaisesRegex(ValueError, "^roster$") as caught):
            cycle.write_checked_batch(folder, report, [], "image")
        self.assertTrue(any("Cannot clean up" in note for note in caught.exception.__notes__))

    def test_batch_recovery_leaves_an_unrelated_replacement_alone(self):
        folder = self.root / "0000"
        folder.mkdir()
        original = Path.replace

        def interrupt(source, target):
            if target == folder / "parity.json":
                original(source, target)
                target.rename(folder / "displaced")
                target.write_bytes(b"unrelated")
                raise OSError("interrupted publication")
            return original(source, target)

        with (patch.object(cycle.batch_reads, "check_roster"), patch.object(Path, "replace", interrupt),
              self.assertRaisesRegex(OSError, "interrupted publication")):
            cycle.write_checked_batch(folder, {"parity": []}, [], "image")
        self.assertEqual((folder / "parity.json").read_bytes(), b"unrelated")
        self.assertFalse((folder / "rejected-parity.json").exists())
        self.assertTrue((folder / "rejected-batch.json").is_file())

    def test_rejected_roster_never_appears_as_a_finished_batch(self):
        rows = [{"group": "items", "registry": "item", "id": key, "entry": key,
                 "variant": "air", "class": "Item", "pos": [0, 0, 0], "details": {"ticks": [0]}}
                for key in ("a", "b")]
        out = self.root / "results"
        image = "sha256:" + "a" * 64

        def run(probes, folder, **options):
            folder.mkdir()
            lane = {(probes[0]["id"], "live", 0): "ok"}
            return {"java-ref": lane, "coagulate": lane}, [], image

        original = cycle.parity_map.batch_report

        def changed(probes, lanes, diffs):
            report = original(probes, lanes, diffs)
            if probes[0]["id"] == "a":
                report["parity"][0]["pos"][0] = 1
            return report

        with (patch.object(cycle.parity_report, "all_probes", return_value=rows),
              patch.object(cycle.parity_lab, "run", side_effect=run), patch.object(cycle, "verify_binary"),
              patch.object(cycle.parity_map, "batch_report", side_effect=changed)):
            cycle.run(out, "12345678", float("inf"))
        order = [batch["probes"][0] for batch in json.loads((out / "schedule.json").read_text())]
        good = out / f"{order.index('b'):04d}"
        bad = out / f"{order.index('a'):04d}"
        self.assertEqual(list(out.rglob("parity.json")), [good / "parity.json"])
        self.assertEqual(list(out.rglob("batch.json")), [good / "batch.json"])
        rejected = json.loads((bad / "rejected-batch.json").read_text())["parity"]
        self.assertEqual(rejected, json.loads((bad / "rejected-parity.json").read_text()))
        self.assertEqual(rejected[0]["pos"], [1, 0, 0])
        self.assertEqual(json.loads((out / "missing.json").read_text()),
                         {"a": {"reason": "batch_error", "batch": order.index("a")}})
        self.assertEqual(json.loads((out / "latest.json").read_text())["passed"], 1)

    def test_bad_batch_does_not_erase_independent_evidence(self):
        rows = [{"group": "items", "registry": "item", "id": key, "entry": key,
                 "variant": "air", "class": "Item", "pos": [0, 0, 0], "details": {"ticks": [0]}}
                for key in ("first", "timeout", "invalid", "malformed", "short", "last")]
        self.enterContext(patch.object(cycle.parity_report, "all_probes", return_value=rows))

        def run(probes, folder, **options):
            folder.mkdir()
            key = probes[0]["id"]
            if key == "timeout":
                raise cycle.subprocess.TimeoutExpired("verify", 60)
            if key == "invalid":
                raise ValueError("invalid lane")
            if key == "malformed":
                raise TypeError("invalid comparison record")
            if key == "short":
                raise StopIteration
            lane = {(key, "live", 0): "stone"}
            return {"java-ref": lane, "coagulate": lane}, [], "sha256:" + "a" * 64

        out = self.root / "results"
        with patch.object(cycle.parity_lab, "run", side_effect=run), patch.object(cycle, "verify_binary"):
            cycle.run(out, "12345678", float("inf"))
        sample = json.loads((out / "sample.json").read_text())
        self.assertEqual({row["id"]: row["status"] for row in sample},
                         {"first": "pass", "timeout": "missing", "invalid": "missing", "malformed": "missing",
                          "short": "missing", "last": "pass"})
        errors = [json.loads(p.read_text()) for p in out.glob("*-error.json")]
        self.assertEqual(json.loads((out / "latest.json").read_text())["missing_by_reason"],
                         dict(unsupported=0, batch_error=4, unstarted=0, incomplete_evidence=0))
        self.assertEqual({error["probes"][0]: error["type"] for error in errors},
                         {"timeout": "TimeoutExpired", "invalid": "ValueError", "malformed": "TypeError",
                          "short": "StopIteration"})
        self.assertTrue(all(error["type"] in error["traceback"] for error in errors))
