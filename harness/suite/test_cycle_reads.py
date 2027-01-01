import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from .cause_owners import owner
from .cycle_reads import audit
from .difference_ranking import DifferenceRanking, fields, path_part


class CycleReads(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.rows = [dict(id=f"item/{i}", registry="item", entry="item", variant="air",
                          group="items", pos=[8, 65, 8], details={"ticks": [0]}, **{"class": "Item"}) for i in range(10)]
        self.schedule = [dict(queue="items/air", index=i, probes=[row["id"]])
                         for i, row in enumerate(self.rows)]
        self.setup_plan({"items/air": 10})

    def write(self, path, value):
        (self.root / path).write_text(json.dumps(value))

    def setup_plan(self, planned, unsupported=None):
        self.write("selection.json", dict(seed=1, probes=self.rows))
        self.digest = hashlib.sha256((self.root / "selection.json").read_bytes()).hexdigest()
        self.write("planned.json", planned)
        self.write("unsupported.json", unsupported or {})
        self.write("schedule.json", self.schedule)

    def record(self, slot, rows, status="pass", image="sha256:" + "a" * 64):
        folder = self.root / f"{slot:04d}"
        folder.mkdir(exist_ok=True)
        results = [{k: v for k, v in row.items() if k != "group"} |
                   dict(status=status, diffs=int(status == "fail")) for row in rows]
        self.write(folder / "batch.json", dict(candidate_image_id=image, parity=results,
                   differences=[{"kind": "world"}] if status == "fail" else [],
                   unassigned=[0] if status == "fail" else [],
                   missing_reads=[[r["id"], "live", 0] for r in rows] if status == "missing" else []))
        self.write(folder / "parity.json", results)

    def test_strict_threshold_and_inclusive_prefix(self):
        for i, row in enumerate(self.rows):
            self.record(i, [row], "fail" if i == 0 else "pass")
        result = audit(self.root, self.digest, 8)
        self.assertEqual((result["passed"], result["failed"], result["missing"]), (8, 1, 1))
        self.assertEqual(result["failed_by_cause"], {"direct": 0, "shared": 1})
        self.assertEqual(result["earliest_below_ten_percent"], 9)
        self.record(9, self.rows[9:], "missing")
        result = audit(self.root, self.digest, 9)
        self.assertEqual(result["missing_by_reason"]["incomplete_evidence"], 1)
        self.assertIsNone(result["earliest_below_ten_percent"])

    def test_deadline_skip_between_completed_slots_counts_unstarted(self):
        # A worker can miss the deadline while a later slot completes (#6444).
        self.record(0, self.rows[:1])
        self.record(2, self.rows[2:3])
        self.write("0001-skipped.json", self.schedule[1] | {"reason": "deadline"})
        result = audit(self.root, self.digest, 2, top=1)
        self.assertEqual((result["passed"], result["missing_by_reason"]["unstarted"]), (2, 8))
        for record in (self.schedule[2] | {"reason": "deadline"}, self.schedule[1] | {"reason": "error"}):
            self.write("0001-skipped.json", record)
            with self.subTest(record=record), self.assertRaises(ValueError):
                audit(self.root, self.digest, 2)
        (self.root / "0001-skipped.json").unlink()
        with self.assertRaises(FileNotFoundError):
            audit(self.root, self.digest, 2)

    def test_first_observed_crossing_survives_later_slots_and_excludes_missing_reads(self):
        for i in range(10, 21):
            self.rows.append(self.rows[0] | {"id": f"item/{i}"})
            self.schedule.append(dict(queue="items/air", index=i, probes=[f"item/{i}"]))
        self.setup_plan({"items/air": 21})
        for i, row in enumerate(self.rows):
            self.record(i, [row], "missing" if i == 18 else "fail")
        for through, expected in ((17, 18), (18, 19), (19, 19), (20, 19)):
            with self.subTest(through=through):
                report = audit(self.root, self.digest, through)
                self.assertEqual(report["earliest_below_ten_percent"], expected)
        self.assertEqual(report["missing"], 1)
        self.assertEqual(report["failed"], 20)

    def test_ranking_preserves_totals_and_skips_failed_slots(self):
        for i in range(3):
            self.record(i, [self.rows[i]], "fail")
            path = f"{i:04d}/batch.json"
            batch = json.loads((self.root / path).read_text())
            batch["differences"] = [dict(kind="packet", key="play/s2c/block_update", field="count")]
            self.write(path, batch)
        self.write("0000-error.json", self.schedule[0])
        result = audit(self.root, self.digest, 2, top=1, owners=1)
        grouped = result.pop("owners")
        self.assertEqual(grouped, {"blocks": result["ranking"]})
        only = audit(self.root, self.digest, 2, owners=1)
        self.assertEqual(only["owners"], grouped)
        self.assertNotIn("ranking", only)
        with self.assertRaises(ValueError):
            audit(self.root, self.digest, 2, owners=-1)
        self.assertEqual(result.pop("ranking"), [
            dict(kind="packet", name="play/s2c/block_update", field="count", probes=2,
                 example=dict(slot=1, difference=0, probe="item/1"))])
        self.assertEqual(result.pop("failed_without_ranked_cause"), 0)
        self.assertEqual(result, audit(self.root, self.digest, 2))
        with self.assertRaises(ValueError):
            audit(self.root, self.digest, 2, top=-1)

    def test_ranking_world_and_command_keys(self):
        for name, field in (("chunk", "block_ticks"), ("chunk typed value", "block_ticks/*/t"),
                            ("chunks", "missing in java-ref"), ("level.dat", '["Data", "difficulty"]'),
                            ("folder overworld/poi", "missing in coagulate")):
            with self.subTest(name=name):
                self.assertEqual(list(fields(dict(kind="world", key=name, field=field))), [("world", name, field)])
        command = dict(kind="observation", key='step 8 rcon: "data modify block 0 1 2"', field="output")
        self.assertEqual(list(fields(command)), [("observation", "data", "output")])
        # Archived client_block and missing-step labels (#6007).
        block = dict(command, key='step 192 client_block: ["Probe", 8, 65, 8]')
        self.assertEqual(list(fields(block)), [("observation", "step client_block", "output")])
        self.assertEqual(list(fields(command | {"key": "step 192", "field": "missing"})),
                         [("observation", "step", "missing")])
        for diff in (command | {"key": "step 8 rcon: data"}, command | {"kind": "unknown"},
                     dict(kind="run", server="java-ref"), dict(kind="world", key="chunk", field=[])):
            with self.subTest(diff=diff), self.assertRaises(ValueError):
                list(fields(diff))

    def test_ranking_run_counts_each_missing_probe_once(self):
        run = dict(kind="run", server="java-ref", error="missing lane")
        ranking = DifferenceRanking()
        ranking.add(3, dict(parity=self.rows[:2], differences=[run, run], unassigned=[]),
                    {"item/0": "missing", "item/1": "missing"})
        expected = [dict(kind="run", name="java-ref", field="missing lane", probes=2,
                         example=dict(slot=3, difference=0, probe="item/0"))]
        self.assertEqual(ranking.top(1), expected)
        self.assertEqual(ranking.by_owner(1), {"harness": expected})

    def test_ranking_groups_region_files_after_location_check(self):
        diffs = []
        for region in ("r.-1.0.mca", "r.10.-2.mca"):
            name = "overworld/entities/" + region
            cells = [[[name], "a", "b"], [[name, ["Entities", 2]], "a", "b"]]
            diffs.append(dict(kind="world", key="file " + name, field="content", cells=cells))
        ranking = DifferenceRanking()
        ranking.add(1, dict(parity=self.rows[:1], differences=diffs, unassigned=[0, 1]), {"item/0": "shared"})
        rows = ranking.by_owner(5)["entities"]
        self.assertEqual([(r["kind"], r["name"], r["probes"]) for r in rows],
                         [(k, "overworld/entities/r.X.X.mca", 1) for k in ("file", "path")])
        diffs[0]["cells"] = diffs[1]["cells"]
        with self.assertRaisesRegex(ValueError, "location"):
            list(fields(diffs[0]))

    def test_ranking_owner_priority(self):
        variable = "harness (run-to-run)"
        cases = [
            ("path", "data/minecraft/weather.dat", ["data"], variable),
            ("path", "data/minecraft/world_clocks.dat", ["data", "total_ticks"], variable),
            ("path", "players/stats/a", ["stats", "minecraft:play_time"], variable),
            ("path", "players/advancements/a", ["a", "criteria", "b"], variable),
            ("path", "players/advancements/a", ["a", "criteria", ["keys"]], "progress"),
            ("path", "players/data/a", ["recipeBook", "recipes"], "progress"),
            ("path", "players/data/a", ["attributes", None], variable),
            ("path", "players/data/a", ["warden", "ticks_since_last_warning"], variable),
            ("path", "players/data/a", ["Motion"], "server"),
            ("world", "folder overworld/poi", "missing", "entities"),
            ("file", "data/minecraft/chunk_tickets.dat", "content", "light"),
            ("world", "level.dat_old", "content", "server"),
            ("world", "chunk", "block_entities", "blockentity"),
            ("world", "chunk", "fluid_ticks", "blocks"),
            ("world", "chunk typed value", "sections/*/SkyLight", "light"),
            ("world", "chunk typed value", "sections/*/biomes", "worldgen"),
            ("world", "chunks", "missing", "server"),
            ("packet", "play/s2c/move_entity_pos", "count", "entities"),
            ("packet", "play/s2c/container_set_slot", "count", "gameplay"),
            ("packet", "s2c first-occurrence order", "play/s2c/sound", "blocks"),
            ("packet", "play/s2c/unknown", "count", "unowned"),
            ("observation", "execute", "output", "commands"),
        ]
        for kind, name, field, expected in cases:
            with self.subTest(name=name, field=field):
                self.assertEqual(owner(kind, name, field), expected)

    def test_ranking_limits_each_owner_and_preserves_command_examples(self):
        diffs = [dict(kind="observation", key=f'step {i} rcon: "{command}"', field="output")
                 for i, command in enumerate(("data modify block", "data get entity @s", "execute as @s"))]
        ranking = DifferenceRanking()
        ranking.add(8, dict(parity=self.rows[:1], differences=diffs, unassigned=[0, 1, 2]), {"item/0": "shared"})
        self.assertEqual([r["probes"] for r in ranking.top(5)], [1, 1])
        self.assertEqual(ranking.by_owner(1), {
            lead: [dict(kind="observation", name="data", field="output", probes=1,
                        example=dict(slot=8, difference=i, probe="item/0"))]
            for i, lead in enumerate(("commands", "entities"))})
        self.assertEqual(len(ranking.by_owner(2)["commands"]), 2)

    def test_ranking_preserves_typed_properties_and_chunk_coordinates(self):
        for part in (["chunk", -2, 0], ["length"], ["keys"], ["element"], ["bytes"], ["duplicate", 3]):
            self.assertEqual(path_part(part), part)
        for part in (["chunk", True, 0], ["chunk", 0, None], [], [1], ["unknown"], None):
            with self.assertRaises(ValueError):
                path_part(part)

    def test_rank_once_per_failed_owner_and_group_only_numeric_path_indices(self):
        packet = dict(kind="packet", key="play/s2c/block_update", field="count")
        cells = [[["tickets.dat", ["data", i, "pos"]], "left", "right"] for i in (0, 1, "1")]
        saved = dict(kind="world", key="file tickets.dat", cells=cells)
        batch = dict(parity=self.rows[:3], unassigned=[1, 2, 3],
                     differences=[packet | dict(probe_id="item/0"), packet, saved, saved,
                                  packet | dict(probe_id="item/1", field="value"),
                                  packet | dict(probe_id="item/2", field="missing")])
        ranking = DifferenceRanking()
        ranking.add(7, batch, {"item/0": "direct", "item/1": "direct", "item/2": "missing"})
        rows = ranking.top(10)
        self.assertEqual([r["probes"] for r in rows], [2, 2, 2, 1])
        self.assertEqual([r["field"] for r in rows], ["count", ["data", "1", "pos"],
                                                     ["data", None, "pos"], "value"])
        self.assertEqual(rows[-1]["example"], dict(slot=7, difference=4, probe="item/1"))
        for loc in ([], ["wrong.dat"], ["tickets.dat", [True]], ["tickets.dat", "data"]):
            cells[0][0] = loc
            with self.subTest(loc=loc), self.assertRaises(ValueError):
                DifferenceRanking().add(7, batch, {"item/0": "direct"})

    def test_failed_slot_overrides_stale_success_only_for_matching_roster(self):
        self.record(0, self.rows[:1])
        self.write("0000-error.json", self.schedule[0] | {"error": "timeout"})
        result = audit(self.root, self.digest, 0)
        self.assertEqual(result["missing_by_reason"]["batch_error"], 1)
        self.assertEqual(result["passed"], 0)
        self.write("0000-error.json", self.schedule[1])
        with self.assertRaisesRegex(ValueError, "Wrong failed batch"):
            audit(self.root, self.digest, 0)

    def test_reject_changed_schedule_digest_image_and_unfinished_slot(self):
        with self.assertRaises(FileNotFoundError):
            audit(self.root, self.digest, 0)
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            audit(self.root, "0" * 64, 0)
        self.record(0, self.rows[:1], image=None)
        with self.assertRaisesRegex(ValueError, "image"):
            audit(self.root, self.digest, 0)
        self.write("schedule.json", self.schedule[::-1])
        with self.assertRaisesRegex(ValueError, "schedule.json"):
            audit(self.root, self.digest, 0)

    def test_compact_positions_and_unsupported_ids(self):
        row = {"group": "blocks", "variant": "gravity", "registry": "block",
               "entry": "sand", "class": "SandBlock", "id": "block/1", "pos": [88, 65, 72],
               "details": {"ticks": [0]}}
        self.rows = [row, self.rows[0] | {"group": "unknown"}]
        self.schedule = [dict(queue="blocks/gravity", index=0, probes=["block/1"])]
        self.setup_plan({"blocks/gravity": 1}, {"item/0": "no runner for unknown/air"})
        self.record(0, [row | {"pos": [8, 65, 8]}])
        self.write("0000-layout.json", [dict(id=row["id"], pos=[8, 65, 8])])
        result = audit(self.root, self.digest, 0)
        self.assertEqual(result["missing_by_reason"]["unsupported"], 1)
        self.assertEqual(result["passed"], 1)
        self.write("0000-layout.json", [dict(id=row["id"], pos=row["pos"])])
        with self.assertRaisesRegex(ValueError, "layout"):
            audit(self.root, self.digest, 0)
