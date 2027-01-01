"""Regression tests for type and path identity in saved worlds."""

import gzip
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch
import zlib

from harness.diff import anvil, worlddiff, worldfiles
from harness.joinkit.wire import DecodeError, Reader, typed_nbt_payload


def named(kind, name, value):
    return struct.pack(">BH", kind, len(name)) + name.encode() + value


def compound(name, *tags):
    return named(10, name, b"".join(tags) + b"\x00")


class SavedEvidenceTest(unittest.TestCase):
    def setUp(self):
        self.a, self.b = [Path(self.enterContext(tempfile.TemporaryDirectory())) for _ in range(2)]

    def compare(self, left, right):
        for folder, data in ((self.a, left), (self.b, right)):
            (folder / "level.dat").write_bytes(gzip.compress(compound("", data)))
        return worlddiff.compare_level("save", self.a, self.b)

    def test_numbers_and_empty_lists_keep_their_types(self):
        for a, b in ((named(3, "x", struct.pack(">i", 1)), named(4, "x", struct.pack(">q", 1))),
                     (named(9, "x", bytes(5)), named(9, "x", b"\x0a" + bytes(4)))):
            with self.subTest(a=a):
                diff, = self.compare(compound("Data", a), compound("Data", b))
                self.assertNotEqual(diff["java"], diff["coagulate"])

    def test_level_clocks_require_long_tags(self):
        sibling = named(1, "other", b"\x01")
        for name in ("Time", "LastPlayed"):
            valid = compound("Data", sibling, named(4, name, struct.pack(">q", 222)))
            later = compound("Data", sibling, named(4, name, struct.pack(">q", 223)))
            self.assertEqual(self.compare(valid, later), [])
            for tag in (b"", named(3, name, struct.pack(">i", 222)), named(8, name, b"\x00\x01x")):
                with self.subTest(name=name, tag=tag):
                    diff, = [d for d in self.compare(valid, compound("Data", sibling, tag)) if "keys" not in d["field"]]
                    self.assertEqual(diff["field"], f'["Data", "{name}"]')
                    self.assertNotEqual(diff["java"], diff["coagulate"])

    def test_literal_paths_and_root_siblings(self):
        value = named(1, "b", b"\x01")
        for left, right in ((compound("Data", compound("a", value)), compound("Data", named(1, "a.b", b"\x01"))),
                            (compound("Data") + value, compound("Data")),
                            (compound("Data", named(1, "Time.b", b"\x01")), compound("Data"))):
            with self.subTest(left=left):
                self.assertTrue(self.compare(left, right))
                self.assertEqual(self.compare(left, left), [])

    def test_missing_or_scalar_data_is_not_a_valid_level(self):
        for data in (b"", named(1, "Data", b"\x00")):
            diff, = self.compare(compound("Data"), data)
            self.assertEqual((diff["server"], diff["field"]), ("coagulate", "read"))

    def test_missing_external_chunk_fails_the_correct_lane(self):
        for folder in (self.a, self.b):
            region = Path(anvil.region_folder(folder))
            region.mkdir(parents=True)
            header = struct.pack(">I", 513) + bytes(8188)
            (region / "r.0.0.mca").write_bytes(header + struct.pack(">iB", 1, 0x83))
        for folder, lane in ((self.a, "java-ref"), (self.b, "coagulate")):
            diff, = worlddiff.compare_worlds("save", self.a, self.b)
            self.assertEqual((diff["key"], diff["field"]), ("read", lane))
            self.assertIn("c.0.0.mcc", diff["detail"])
            (Path(anvil.region_folder(folder)) / "c.0.0.mcc").write_bytes(compound(""))

    def test_duplicate_keys_fail_in_saved_compounds_only(self):
        first, last = named(1, "a", b"\x01"), named(1, "a", b"\x02")
        for pair in (first + first, first + last, last + first):
            for field in (pair, compound("nested", pair), named(9, "list", b"\x0a\x00\x00\x00\x01" + pair + b"\x00")):
                for typed in (False, True):
                    with self.assertRaisesRegex(DecodeError, "duplicate NBT key"):
                        anvil.read_named_nbt(compound("", field), typed)
                diff, = self.compare(compound("Data", first), compound("Data", field))
                self.assertEqual((diff["field"], diff["server"]), ("read", "coagulate"))
        for typed in (False, True):
            anvil.read_named_nbt(compound("", compound("left", first), compound("right", last)), typed)
        self.assertEqual(Reader(b"\x0a" + first + last + b"\x00").nbt(), {"a": 2})
        self.assertEqual(typed_nbt_payload(Reader(first + last + b"\x00"), 10).value["a"].value, 2)

    def test_duplicate_region_keys_cannot_hide_behind_matching_values(self):
        header = struct.pack(">I", 513) + bytes(8188)
        for folder in (self.a, self.b):
            Path(anvil.region_folder(folder)).mkdir(parents=True)
        for key in ("xPos", "zPos", "DataVersion"):
            valid = named(3, key, struct.pack(">i", 5141 if key == "DataVersion" else 0))
            other = named(3, key, struct.pack(">i", 123))
            for fields in (valid + other, other + valid, valid + valid):
                for folder, tags in ((self.a, valid), (self.b, fields)):
                    data = zlib.compress(compound("", tags))
                    path = Path(anvil.region_folder(folder)) / "r.0.0.mca"
                    path.write_bytes(header + struct.pack(">iB", len(data) + 1, 2) + data)
                diff, = worlddiff.compare_worlds("save", self.a, self.b)
                self.assertEqual((diff["key"], diff["field"]), ("read", "coagulate"))
                self.assertIn(f"duplicate NBT key '{key}'", diff["detail"])

    def test_region_stream_ends_at_declared_length(self):
        payload = compound("")
        for folder in (self.a, self.b):
            Path(anvil.region_folder(folder)).mkdir(parents=True)
            (folder / "level.dat").write_bytes(compound("", compound("Data")))

        def write(folder, kind, data):
            header = struct.pack(">I", 513) + bytes(8188)
            body = struct.pack(">iB", len(data) + 1, kind) + data
            (Path(anvil.region_folder(folder)) / "r.0.0.mca").write_bytes(header + body.ljust(4096, b"x"))

        def header(method=0x16, compressed=0, size=0, checksum=0):
            return b"LZ4Block" + struct.pack("<Biii", method, compressed, size, checksum)

        write(self.a, 2, zlib.compress(payload))
        checksum = anvil.xxh32(payload, 0x9747B28C) & 0x0FFFFFFF
        n = len(payload)
        block = header(0x16, n, n, checksum) + payload
        for kind, good in ((1, gzip.compress(payload)), (2, zlib.compress(payload)), (4, block + header()),
                           (4, header(0x26, n + 1, n, checksum) + b"\x40" + payload + header())):
            write(self.b, kind, good)
            self.assertEqual(worlddiff.compare_worlds("save", self.a, self.b), [])
            for bad in (good[:-1], good + good, good + b"x"):
                write(self.b, kind, bad)
                diff, = worlddiff.compare_worlds("save", self.a, self.b)
                self.assertEqual((diff["key"], diff["field"]), ("read", "coagulate"))
        for bad in (header(0x16, n, n + 1, checksum) + payload + header(),
                    header(0x16, n, n, checksum | 1 << 28) + payload + header(),
                    header(0x26, -1, n) + header(), header(0x20, 1, 1025) + b"x" + header(),
                    block + header(compressed=7), block + header(checksum=12), block + header(0x36)):
            write(self.b, 4, bad)
            diff, = worlddiff.compare_worlds("save", self.a, self.b)
            self.assertEqual((diff["key"], diff["field"]), ("read", "coagulate"))

    def test_lz4_truncation_and_output_bounds(self):
        for data in (b"\xf0", b"\x40abc", b"\x10a\x01", b"\x1fa\x01\x00", b"\x10a\x01\x00"):
            with self.assertRaises(anvil.AnvilError):
                anvil.lz4_block(data, 3)

    def test_region_ownership_is_unambiguous(self):
        region = Path(anvil.region_folder(self.a))
        region.mkdir(parents=True)
        path = region / "r.0.0.mca"
        body = struct.pack(">iB", 5, 3) + compound("")
        path.write_bytes(struct.pack(">II", 514, 769) + bytes(8184) + body.ljust(4096, b"\x00") + body)
        with self.assertRaisesRegex(anvil.AnvilError, "overlaps"):
            anvil.read_region(path)
        header = struct.pack(">I", 513) + bytes(8188)
        path.write_bytes(header + struct.pack(">iB", 2, 0x83) + b"x")
        with self.assertRaisesRegex(anvil.AnvilError, "inline data"):
            anvil.read_region(path)
        path.write_bytes(header + body)
        (region / "r.00.0.mca").write_bytes(header + body)
        self.assertEqual(anvil.read_chunks(self.a), {(0, 0): {}})
        self.assertEqual(anvil.region_coordinates("r.-67108864.67108863.mca"), (-67108864, 67108863))

    def test_misnamed_regions_are_unloaded_and_compared_by_bytes(self):
        from harness.diff.test_rules import chunk_nbt, write_world

        for world in (self.a, self.b):
            write_world(world, {(0, 0): chunk_nbt(0, 0, [])}, {})
        original = Path(anvil.region_folder(self.b)) / "r.0.0.mca"
        for name in ("r.00.0.mca", "r.0.-0.mca", "r.０.0.mca", "r.0.0.mca\n", "r.+0.0.mca",
                     "r.0.0.mca.bak", "r.-67108865.0.mca", "r.0.67108864.mca"):
            with self.subTest(name=name):
                path = original.rename(original.with_name(name))
                self.assertEqual(anvil.read_chunks(self.b), {})
                with self.assertRaises(anvil.AnvilError):
                    anvil.read_region(path)
                relative = worldfiles.OVERWORLD_REGION + name
                self.assertEqual(worldfiles.read_file(self.b, relative), {(("bytes",),): path.read_bytes().hex()})
                for a, b, side in ((self.a, self.b, "coagulate"), (self.b, self.a, "java-ref")):
                    diffs = worlddiff.compare_worlds("save", a, b)
                    self.assertIn(("chunks", "missing in " + side), [(d["key"], d["field"]) for d in diffs])
                    self.assertIn("file " + relative, [d["key"] for d in diffs])
                other = Path(anvil.region_folder(self.a)) / name
                other.write_bytes(path.read_bytes() + b"x")
                diff, = worldfiles.compare_world_files("save", self.a, self.b)
                self.assertEqual(diff["key"], "file " + relative)
                other.unlink()
                path.rename(original)

    def test_incomplete_scans_are_lane_failures(self):
        from harness.diff import compare_runs
        from harness.diff.test_rules import chunk_nbt, write_world

        for world in (self.a, self.b):
            write_world(world, {(0, 0): chunk_nbt(0, 0, [])}, {})
            (world / "players/stats").mkdir(parents=True)
        stats = self.b / "players/stats"
        (stats / "test.json").write_text("{}")
        scan = worldfiles.os.scandir

        def denied(path):
            if Path(path) == stats:
                raise PermissionError("denied")
            return scan(path)

        def check(path):
            for a, b, lane in ((self.a, self.b, "coagulate"), (self.b, self.a, "java-ref")):
                for compare in (worlddiff.compare_worlds, worldfiles.compare_world_files):
                    failure, = compare("save", a, b)
                    self.assertEqual((failure["key"], failure["field"]), ("read", lane))
                    self.assertIn(path, failure["detail"])
                    self.assertEqual(compare_runs.mask_vanilla_unstable([failure], [failure]), ([failure], []))

        with patch.object(worldfiles.os, "scandir", side_effect=denied):
            check("players/stats")
        with tempfile.TemporaryDirectory() as outside:
            target = stats.rename(Path(outside) / "stats")
            stats.symlink_to(target)
            check("players/stats")
            stats.unlink()
            stats.mkdir()
            (stats / "test.json").symlink_to(target / "test.json")
            check("players/stats/test.json")
            (stats / "test.json").unlink()
            self.assertEqual(worlddiff.compare_worlds("save", self.a, self.b), [])
            region = Path(anvil.region_folder(self.b))
            region.symlink_to(region.rename(Path(outside) / "region"))
            with patch.object(anvil, "read_chunks", side_effect=AssertionError("followed region link")):
                check("overworld/region")

    def test_unreadable_files_after_listing_retain_the_lane_and_path(self):
        from harness.diff import compare_runs
        from harness.diff.test_rules import chunk_nbt, named_nbt, write_world

        chunk = chunk_nbt(0, 0, [])
        for world in (self.a, self.b):
            write_world(world, {(0, 0): chunk}, {})
            (world / "players/stats").mkdir(parents=True)
            (world / "players/stats/test.json").write_text("{}")
        region = worldfiles.OVERWORLD_REGION + "r.0.0.mca"
        external = worldfiles.OVERWORLD_REGION + "c.0.0.mcc"
        original_open = open

        def check(name, compare=worlddiff.compare_worlds, skip=0):
            for a, b, lane in ((self.a, self.b, "coagulate"), (self.b, self.a, "java-ref")):
                opened = 0

                def deny(path, *args, **kwargs):
                    nonlocal opened
                    if Path(path) == self.b / name:
                        opened += 1
                        if opened > skip:
                            raise PermissionError("denied")
                    return original_open(path, *args, **kwargs)

                with patch("builtins.open", side_effect=deny):
                    diff, = compare("save", a, b)
                self.assertIn(lane, diff["field"])
                self.assertIn(name, diff["key"] + diff["detail"])
                self.assertEqual(compare_runs.mask_vanilla_unstable([diff], [diff]), ([diff], []))

        check("players/stats/test.json")
        check(region)
        for world in (self.a, self.b):
            (world / external).write_bytes(named_nbt(chunk))
        header = struct.pack(">I", 513) + bytes(8188)
        (self.a / region).write_bytes(header + struct.pack(">iB", 1, 0x83))
        check(region, worldfiles.compare_world_files)
        check(region, skip=1)
        check(external, worldfiles.compare_world_files)
        (self.b / region).write_bytes((self.a / region).read_bytes())
        check(external)
        self.assertEqual(worlddiff.compare_worlds("save", self.a, self.b), [])

    def test_chunk_views_share_the_scanned_files_and_one_read(self):
        from harness.diff.test_rules import chunk_nbt, write_world

        for folder, probe in ((self.a, 42), (self.b, ("long", 42))):
            write_world(folder, {(0, 0): dict(chunk_nbt(0, 0, []), probe=probe)}, {})
        for a, b in ((self.a, self.b), (self.b, self.a)):
            with (patch.object(anvil.os, "listdir", side_effect=AssertionError("listed twice")),
                  patch.object(anvil, "region_bytes", wraps=anvil.region_bytes) as read):
                diff, = worlddiff.compare_worlds("save", a, b)
                self.assertEqual((diff["key"], diff["field"]), ("chunk typed value", "probe"))
                self.assertEqual(read.call_count, 2)
        data = compound("", named(7, "bytes", struct.pack(">i", 3) + bytes([0, 128, 255])),
                        named(9, "mixed", struct.pack(">Bi", 10, 1) + named(1, "", b"\x07") + b"\0"))
        self.assertEqual(anvil.plain_value(anvil.read_named_nbt(data, typed=True)), anvil.read_named_nbt(data))

    def test_invalid_json_is_a_read_failure(self):
        (self.a / "data.json").write_text("{}")
        for value in ("NaN", "Infinity", "-Infinity", "1e999", "[" * 2000 + "]" * 2000):
            (self.b / "data.json").write_text(value)
            diff, = worldfiles.compare_world_files("save", self.a, self.b)
            self.assertEqual(diff["field"], "read coagulate")
