"""Publication controls for sampled parity results."""

import fcntl
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from harness.diff import parity_publish as publisher, parity_sample


class PublishTest(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory()))
        self.run = self.home / "run"
        self.run.mkdir()
        self.output = self.home / ".cache/coagulate/parity"
        self.enterContext(patch.object(Path, "home", return_value=self.home))
        self.plan = [{"group": "blocks", "id": f"block/{i}/debug", "class": "Block"} for i in range(8)]
        self.plan.append({"group": "items", "id": "item/stone/air", "class": "Item"})
        self.enterContext(patch.object(publisher.parity_report, "all_probes", return_value=self.plan))
        self.ledger = self.enterContext(patch.object(publisher.class_ledger, "resolve_classes", return_value={
            "Block": {"owner": "blocks"}, "Item": {"owner": "inventory"}}))
        self.commit = "abc12345"
        self.enterContext(patch.object(parity_sample, "SAMPLE_SIZE", 3))
        selected, populations = parity_sample.draw(self.plan, 3, 42)
        statuses = {selected[0]["id"]: "pass", selected[1]["id"]: "fail"}
        self.latest, self.sample = parity_sample.report(self.commit, 42, populations, selected, statuses)
        self.binary = self.run / "source/harness/coagulate/bin/coagulate"
        self.binary.parent.mkdir(parents=True)
        self.binary.write_bytes(b"pinned build")
        self.latest.update(cycle_id=self.run.name, candidate_sha256=hashlib.sha256(self.binary.read_bytes()).hexdigest(),
                           started_at="1999-01-01T00:00:00+00:00", stop_reason="queues_exhausted",
                           unsupported=1, verified_rows=2,
                           missing_by_reason=dict(unsupported=1, batch_error=0, unstarted=0, incomplete_evidence=0))

    def publish(self):
        (self.run / "latest.json").write_text(json.dumps(self.latest))
        (self.run / "sample.json").write_text(json.dumps(self.sample))
        publisher.publish(self.run, self.commit)

    def snapshot(self):
        return {p: p.read_bytes() for p in self.output.glob("*.json")}

    def test_invalid_json_identifies_input_and_preserves_generation(self):
        self.publish()
        generation = (self.output / "current").resolve(strict=True)
        original = self.snapshot()
        for name in ("latest.json", "sample.json"):
            path = self.run / name
            with self.subTest(name=name):
                path.write_text("[")
                with self.assertRaisesRegex(ValueError, name):
                    publisher.publish(self.run, self.commit)
                self.assertEqual((self.output / "current").resolve(strict=True), generation)
                self.assertEqual(self.snapshot(), original)
                path.write_bytes(original[self.output / name])
        with patch.object(publisher, "read_json", side_effect=RecursionError), self.assertRaisesRegex(
                ValueError, "latest.json.*nesting"):
            publisher.publish(self.run, self.commit)
        self.assertEqual((self.output / "current").resolve(strict=True), generation)
        self.assertEqual(self.snapshot(), original)

    def test_failed_first_write_leaves_no_public_links(self):
        with patch.object(Path, "write_text", side_effect=OSError("disk full")), self.assertRaises(OSError):
            publisher.publish_generation(self.home, {"latest.json": self.latest})
        self.assertEqual(list(self.home.iterdir()), [self.run])

    def test_retry_after_interruption_before_first_public_link(self):
        with patch.object(publisher, "link_reports", side_effect=OSError("interrupted")), self.assertRaises(OSError):
            self.publish()
        generation = (self.output / "current").resolve(strict=True)
        self.assertEqual(self.snapshot(), {})
        self.publish()
        self.assertEqual((self.output / "current").resolve(), generation)
        self.assertEqual({path.name for path in self.snapshot()}, {"failures.json", "sample.json", "latest.json"})

    def test_publish_by_owner_with_readable_links(self):
        order = []
        replace = Path.replace

        def record(source, target):
            result = replace(source, target)
            if target.is_symlink():
                self.assertTrue(target.exists())
                order.append(target.name)
            return result

        with patch.object(Path, "replace", record):
            self.publish()
        self.assertEqual(order, ["current", "failures.json", "sample.json", "latest.json"])
        self.ledger.assert_called_once_with(self.home / ".local/share/coagulate/ledger.sqlite", {"Block", "Item"})
        self.assertEqual(json.loads((self.output / "sample.json").read_text()), self.sample)
        self.assertEqual(json.loads((self.output / "failures.json").read_text()),
                         {"blocks": [self.sample[1]["id"]], "inventory": ["item/stone/air"]})
        latest = json.loads((self.output / "latest.json").read_text())
        self.assertEqual(latest, self.latest)
        self.assertEqual((latest["failed"], latest["missing"]), (2, 1))
        self.assertAlmostEqual(latest["estimate_pct"], 100 * 4 / 9)

    def test_same_build_cannot_publish_another_cycles_reports(self):
        for cycle_id in ("other-run", None, False):
            with self.subTest(cycle_id=cycle_id), patch.dict(self.latest, cycle_id=cycle_id):
                with self.assertRaisesRegex(ValueError, "cycle"):
                    self.publish()
        del self.latest["cycle_id"]
        with self.assertRaisesRegex(ValueError, "cycle"):
            self.publish()
        self.ledger.assert_not_called()
        self.assertFalse(self.output.exists())

    def test_reordered_sample_cannot_reuse_the_seeded_digest(self):
        self.sample.reverse()
        with self.assertRaisesRegex(ValueError, "roster"):
            self.publish()
        self.ledger.assert_not_called()
        self.assertFalse(self.output.exists())

    def test_status_swap_preserves_totals_but_fails_digest(self):
        self.sample[0]["status"], self.sample[1]["status"] = "fail", "pass"
        with self.assertRaisesRegex(ValueError, "sample_sha256"):
            self.publish()
        self.assertFalse(self.output.exists())

    def test_publication_requires_the_same_candidate_and_consistent_execution_counts(self):
        for change in ({"started_at": "2099-01-01T00:00:00+00:00"}, {"stop_reason": "unknown"},
                       {"unsupported": 2}, {"verified_rows": True}, {"verified_rows": 1}, {"verified_rows": 3}):
            with self.subTest(change=change), patch.dict(self.latest, change), self.assertRaises(ValueError):
                self.publish()
        self.binary.write_bytes(b"different build")
        with self.assertRaisesRegex(ValueError, "pinned local build"):
            self.publish()
        self.assertFalse(self.output.exists())

    def test_stop_reason_matches_unstarted_count(self):
        for reason, unstarted in (("deadline", 0), ("disk_space", 0), ("queues_exhausted", 1)):
            with (self.subTest(reason=reason), patch.dict(self.latest, stop_reason=reason, unsupported=1 - unstarted),
                  patch.dict(self.latest["missing_by_reason"], unsupported=1 - unstarted, unstarted=unstarted),
                  self.assertRaisesRegex(ValueError, "missing probe counts")):
                self.publish()
        self.ledger.assert_not_called()
        self.assertFalse(self.output.exists())
        for reason, unstarted in (("deadline", 1), ("disk_space", 1), ("queues_exhausted", 0)):
            with (self.subTest(reason=reason), patch.dict(self.latest, stop_reason=reason, unsupported=1 - unstarted),
                  patch.dict(self.latest["missing_by_reason"], unsupported=1 - unstarted, unstarted=unstarted)):
                publisher.validate_execution(self.latest, self.binary)

    def test_inconsistent_missing_reasons_do_not_publish(self):
        for change in ({"batch_error": False}, {"unsupported": 0}, {"extra": 0},
                       {"unstarted": 1, "batch_error": -1}, {"incomplete_evidence": 1}):
            with self.subTest(change=change), patch.dict(self.latest["missing_by_reason"], change):
                with self.assertRaisesRegex(ValueError, "missing probe counts"):
                    self.publish()
        self.assertFalse(self.output.exists())

    def test_interrupted_switch_keeps_complete_previous_generation(self):
        self.publish()
        old = self.snapshot()
        pinned = (self.output / "current").resolve()
        self.publish()
        self.assertEqual((self.output / "current").resolve(), pinned)
        self.sample[1]["status"] = "pass"
        self.latest.update(sample_sha256=parity_sample.sample_digest(self.sample),
                           passed=2, failed=1, estimate_pct=round(800 / 9, 8))
        self.latest["groups"]["blocks"].update(passed=2, failed=0)
        with self.assertRaisesRegex(ValueError, "conflicting"):
            self.publish()
        self.latest["at"] = (publisher.datetime.fromisoformat(self.latest["at"])
                             + publisher.timedelta(seconds=1)).isoformat()
        with patch.object(Path, "replace", side_effect=OSError("interrupted")), self.assertRaises(OSError):
            self.publish()
        self.assertEqual(old, self.snapshot())
        self.assertEqual(list(self.output.glob("report-*")), [pinned])
        self.publish()
        self.assertTrue(all(p.read_bytes() != contents for p, contents in old.items()))
        self.assertTrue(all((pinned / p.name).read_bytes() == contents for p, contents in old.items()))

    def test_error_after_switch_keeps_the_published_generation(self):
        replace = Path.replace

        def interrupt(source, target):
            result = replace(source, target)
            if target.name == "current":
                raise OSError("interrupted after switch")
            return result

        with patch.object(Path, "replace", interrupt), self.assertRaisesRegex(OSError, "after switch"):
            self.publish()
        pinned = (self.output / "current").resolve(strict=True)
        self.assertEqual(json.loads((pinned / "latest.json").read_text()), self.latest)
        self.publish()
        self.assertEqual(list(self.output.glob("report-*")), [pinned])
        self.assertEqual(len(self.snapshot()), 3)

    def test_interrupted_migration_defers_links_for_missing_legacy_files(self):
        replace = Path.replace

        def interrupt(source, target):
            if target.name == "current":
                raise OSError("interrupted")
            return replace(source, target)

        for missing in ("sample.json", "failures.json"):
            with self.subTest(missing=missing), TemporaryDirectory(dir=self.home) as directory:
                folder = Path(directory)
                files = {"sample.json": [], "failures.json": {}, "latest.json": self.latest}
                legacy = {name: "old" for name in files if name != missing}
                for name, data in legacy.items():
                    (folder / name).write_text(data)
                with patch.object(Path, "replace", interrupt), self.assertRaisesRegex(OSError, "interrupted"):
                    publisher.publish_generation(folder, files)
                self.assertEqual({p.name: p.read_text() for p in folder.glob("*.json")}, legacy)
                publisher.publish_generation(folder, files)
                self.assertEqual({p.name: json.loads(p.read_text()) for p in folder.glob("*.json")}, files)

    def test_interrupted_legacy_copy_keeps_only_referenced_backup(self):
        files = {"sample.json": [], "failures.json": {}, "latest.json": self.latest}
        legacy = {name: f"old {name}".encode() for name in files}
        for target in (*files, "current"):
            for after in (False, True):
                with self.subTest(target=target, after=after), TemporaryDirectory(dir=self.home) as directory:
                    folder = Path(directory)
                    for name, data in legacy.items():
                        (folder / name).write_bytes(data)
                    method = "symlink_to" if target == "current" else "write_bytes"
                    original = getattr(Path, method)

                    def interrupt(path, *args, **kwargs):
                        if path.name != target:
                            return original(path, *args, **kwargs)
                        if after:
                            original(path, *args, **kwargs)
                        raise OSError("migration interrupted")

                    with patch.object(Path, method, interrupt), self.assertRaisesRegex(OSError, "migration interrupted"):
                        publisher.publish_generation(folder, files)
                    self.assertEqual({p.name: p.read_bytes() for p in folder.glob("*.json")}, legacy)
                    current = folder / "current"
                    backups = [current.resolve(strict=True)] if target == "current" and after else []
                    self.assertEqual(list(folder.glob("legacy-*")), backups)
                    publisher.publish_generation(folder, files)
                    backup, = folder.glob("legacy-*")
                    self.assertEqual({p.name: p.read_bytes() for p in backup.iterdir()}, legacy)
                    self.assertEqual({p.name: json.loads(p.read_text()) for p in folder.glob("*.json")}, files)

    def test_failed_link_preserves_a_replacement_at_the_generation_path(self):
        files = {"latest.json": self.latest}
        make_link = Path.symlink_to
        for stage, method in (("legacy", "symlink_to"), ("report", "replace")):
            for symlink in (False, True):
                with self.subTest(stage=stage, symlink=symlink), TemporaryDirectory(dir=self.home) as directory:
                    folder = Path(directory)
                    if stage == "legacy":
                        (folder / "latest.json").write_bytes(b"old")
                    displaced = folder / "displaced"

                    def interrupt(source, target):
                        path = folder / target if stage == "legacy" else folder / source.readlink()
                        path.rename(displaced)
                        if symlink:
                            make_link(path, displaced)
                        else:
                            path.mkdir()
                            (path / "marker").write_bytes(b"unrelated")
                        raise OSError("link interrupted")

                    with patch.object(Path, method, interrupt), self.assertRaisesRegex(OSError, "link interrupted"):
                        publisher.publish_generation(folder, files)
                    replacement, = folder.glob(f"{stage}-*")
                    if symlink:
                        self.assertEqual(replacement.readlink(), displaced)
                    else:
                        self.assertEqual((replacement / "marker").read_bytes(), b"unrelated")

    def test_failed_move_does_not_withdraw_an_unrelated_directory(self):
        staged = self.home / "staged"
        staged.mkdir()
        destination = self.home / "destination"

        def interrupt(source, target):
            source.replace(self.home / "elsewhere")
            target.mkdir()
            raise OSError("rename interrupted")

        with patch.object(Path, "rename", interrupt), self.assertRaisesRegex(OSError, "rename interrupted"):
            publisher.move_staged(staged, destination)
        self.assertTrue(destination.is_dir())
        self.assertFalse(staged.exists())

    def test_directory_rename_error_does_not_leave_an_unused_copy(self):
        files = {"sample.json": [], "failures.json": {}, "latest.json": self.latest}
        rename = Path.rename
        for stage in ("legacy", "report"):
            for after in (False, True):
                with self.subTest(stage=stage, after=after), TemporaryDirectory(dir=self.home) as directory:
                    folder = Path(directory)
                    (folder / "latest.json").write_bytes(b"old")

                    def interrupt(source, target):
                        if source.name != stage:
                            return rename(source, target)
                        if after:
                            rename(source, target)
                        raise OSError("rename interrupted")

                    with patch.object(Path, "rename", interrupt), self.assertRaisesRegex(OSError, "rename interrupted"):
                        publisher.publish_generation(folder, files)
                    self.assertEqual((folder / "latest.json").read_bytes(), b"old")
                    self.assertFalse(list(folder.glob("report-*")))
                    self.assertEqual(len(list(folder.glob("legacy-*"))), int(stage == "report"))
                    publisher.publish_generation(folder, files)
                    self.assertEqual(len(list(folder.glob("legacy-*"))), 1)
                    self.assertEqual(list(folder.glob("report-*")), [(folder / "current").resolve(strict=True)])

    def test_migrate_existing_files(self):
        self.output.mkdir(parents=True)
        for name in ("sample.json", "failures.json", "latest.json"):
            (self.output / name).write_text('{"at":"2000-01-01T00:00:00+00:00"}')
        self.publish()
        self.assertEqual(len(self.snapshot()), 3)
        for path in self.snapshot():
            self.assertEqual(path.resolve().parent, (self.output / "current").resolve())

    def test_unrelated_current_file_survives_first_publication(self):
        self.output.mkdir(parents=True)
        current = self.output / "current"
        current.write_bytes(b"unrelated")
        with self.assertRaisesRegex(ValueError, "current"):
            self.publish()
        self.assertEqual(current.read_bytes(), b"unrelated")
        self.assertFalse(current.is_symlink())
        self.assertFalse(list(self.output.glob("report-*")))

    def test_current_cannot_link_to_the_publication_root(self):
        self.output.mkdir(parents=True)
        current = self.output / "current"
        current.symlink_to(".")
        with self.assertRaisesRegex(ValueError, "current"):
            self.publish()
        self.assertEqual(current.readlink(), Path("."))
        self.assertFalse(list(self.output.glob("report-*")))

    def test_missing_current_link_cannot_allow_rollback(self):
        self.publish()
        current = self.output / "current"
        generation = current.resolve(strict=True)
        original = self.snapshot()
        current.unlink()
        with patch.dict(self.latest, at="2000-01-01T00:00:00+00:00"), self.assertRaisesRegex(ValueError, "current"):
            self.publish()
        self.assertFalse(current.is_symlink())
        self.assertEqual(list(self.output.glob("report-*")), [generation])
        for alias, content in original.items():
            self.assertEqual(alias.readlink(), Path("current") / alias.name)
            self.assertEqual((generation / alias.name).read_bytes(), content)

    def test_missing_or_stale_alias_cannot_allow_rollback(self):
        self.publish()
        generation = (self.output / "current").resolve()
        for stale in (True, False):
            alias = self.output / "latest.json"
            alias.unlink()
            if stale:
                alias.write_text('{"at":"1999-01-01T00:00:00+00:00"}')
            with patch.dict(self.latest, at="2000-01-01T00:00:00+00:00"), self.assertRaisesRegex(ValueError, "newer"):
                self.publish()
            self.publish()
            self.assertEqual(alias.resolve(), generation / "latest.json")

    def test_lock_covers_freshness_check_and_switch(self):
        self.publish()
        previous = (self.output / "latest.json").resolve()
        read, replace = Path.read_text, Path.replace
        checked = []

        def require_lock(stage):
            with (self.output / ".publish.lock").open("a") as other, self.assertRaises(BlockingIOError):
                fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
            checked.append(stage)

        def reading(path):
            if path == previous:
                require_lock("read")
            return read(path)

        def switching(path, target):
            if target == self.output / "current":
                require_lock("switch")
            return replace(path, target)

        self.latest["at"] = (publisher.datetime.fromisoformat(self.latest["at"])
                             + publisher.timedelta(seconds=1)).isoformat()
        with patch.object(Path, "read_text", reading), patch.object(Path, "replace", switching):
            self.publish()
        self.assertEqual(checked, ["read", "switch"])

    def test_bad_summary_preserves_previous_publication(self):
        self.publish()
        previous = self.snapshot()
        for change in ({"commit": "deadbeef"}, {"method": "census"}, {"seed": True},
                       {"passed": True}, {"failed": 1}, {"missing": -1}, {"sampled": 4}, {"population": 8},
                       {"groups": {"blocks": self.latest["groups"]["blocks"]}},
                       {"at": "2099-01-01T00:00:00+00:00"}, {"at": "2026-01-01T00:00:00"},
                       {"ci_method": "census"}, {"estimate_pct": 100 / 3}, {"ci95_pct": 101}, {"ci95_pct": 0}):
            with self.subTest(change=change), patch.dict(self.latest, change), self.assertRaises(ValueError):
                self.publish()
        self.assertEqual(self.snapshot(), previous)

    def test_reject_smaller_draw_even_if_totals_match(self):
        with patch.object(parity_sample, "SAMPLE_SIZE", 4), self.assertRaisesRegex(ValueError, "roster"):
            self.publish()
        self.assertFalse(self.output.exists())

    def test_invalid_previous_timestamp_preserves_generation(self):
        self.publish()
        generation = (self.output / "current").resolve(strict=True)
        previous = generation / "latest.json"
        for report in ({}, None, [], {"at": 123}, {"at": "invalid"}, {"at": "2026-01-01T12:00:00"},
                       {"at": "2000-01-01T00:00:00.1234567Z"}):
            with self.subTest(report=report):
                previous.write_text(json.dumps(report))
                before = self.snapshot()
                with self.assertRaises(ValueError) as error:
                    self.publish()
                self.assertIn(str(previous), str(error.exception))
                self.assertEqual((self.output / "current").resolve(strict=True), generation)
                self.assertEqual(self.snapshot(), before)

    def test_execution_times_must_preserve_fractional_seconds(self):
        self.latest["at"] = "2000-01-01T00:00:00.123456Z"
        for field in ("at", "started_at"):
            with (self.subTest(field=field), patch.dict(self.latest, {field: "2000-01-01T00:00:00.1234567Z"}),
                  self.assertRaisesRegex(ValueError, "timestamp")):
                self.publish()
        self.ledger.assert_not_called()
        self.latest["started_at"] = "2000-01-01T01:00:00.123456+01:00"
        self.publish()

    def test_keep_newer_cycle(self):
        self.publish()
        previous = self.snapshot()
        self.latest["at"] = "2000-01-01T00:00:00+00:00"
        with self.assertRaisesRegex(ValueError, "newer"):
            self.publish()
        self.assertEqual(self.snapshot(), previous)

    def test_sample_identity_and_status(self):
        unused = next(row["id"] for row in self.plan if row["id"] not in {s["id"] for s in self.sample})
        for change in ({"id": self.sample[1]["id"]}, {"id": unused}, {"id": "block/0"},
                       {"group": "items"}, {"class": "Item"}, {"status": "skip"}, {"status": "fail"}):
            with self.subTest(change=change), patch.dict(self.sample[0], change), self.assertRaises(ValueError):
                self.publish()
        self.ledger.assert_not_called()
        self.assertFalse(self.output.exists())

    def test_all_missing(self):
        selected, populations = parity_sample.draw(self.plan, 3, 42)
        self.latest, self.sample = parity_sample.report(self.commit, 42, populations, selected, {})
        self.latest["cycle_id"] = self.run.name
        with self.assertRaisesRegex(ValueError, "missing"):
            self.publish()
        self.assertFalse(self.output.exists())

    def test_unresolved_ledger(self):
        self.ledger.side_effect = ValueError("unknown class")
        with self.assertRaisesRegex(ValueError, "unknown class"):
            self.publish()
        self.assertFalse(self.output.exists())
