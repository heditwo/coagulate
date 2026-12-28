"""Check GameTest saves against typed block entity records."""

from pathlib import Path
import unittest
from unittest.mock import patch

from harness.diff import parity_gametests, parity_lab, test_parity_gametests
from harness.joinkit.wire import Tag


class GameTestSavedRecordsTest(unittest.TestCase):
    def setUp(self):
        self.probe, case, owners, result = test_parity_gametests.GameTestProbeTest().lane(1)
        self.reads = parity_gametests.observations(case, owners, result)
        self.instance = Tag("compound", {
            "x": Tag("int", 4), "y": Tag("int", 65), "z": Tag("int", 7),
            "id": Tag("string", "minecraft:test_instance_block"),
            "components": Tag("compound", {}),
            "keepPacked": Tag("byte", 0),
            "data": Tag("compound", {
                "size": Tag("int_array", [1, 1, 1]),
                "ignore_entities": Tag("byte", 0),
                "test": Tag("string", "minecraft:always_pass"),
                "rotation": Tag("string", "clockwise_90"),
                "status": Tag("string", "finished"),
            }),
        })
        self.chunk = Tag("compound", {
            "xPos": Tag("int", 0), "zPos": Tag("int", 0),
            "block_entities": Tag("list", [self.instance], "compound"),
        })

    def verify(self):
        def read_chunks(world, typed=False):
            return {(0, 0): self.chunk} if typed else {}

        with (patch.object(parity_gametests.anvil, "read_chunks", side_effect=read_chunks),
              patch.object(parity_lab, "saved_state", return_value="minecraft:test_instance_block")):
            parity_gametests.verify_save(Path("."), self.probe, self.reads)

    def test_valid_typed_instance(self):
        self.verify()

    def test_duplicate_target(self):
        self.chunk.value["block_entities"].value.append(self.instance)
        with self.assertRaisesRegex(ValueError, "Duplicate saved block entity"):
            self.verify()

    def test_wrong_chunk_coordinates(self):
        self.chunk.value["zPos"] = Tag("int", 1)
        with self.assertRaisesRegex(ValueError, "Wrong chunk coordinates"):
            self.verify()

    def test_absent_components(self):
        del self.instance.value["components"]
        with self.assertRaisesRegex(ValueError, "differs from final read"):
            self.verify()

    def test_keep_packed_requires_byte(self):
        self.instance.value["keepPacked"] = Tag("int", 0)
        with self.assertRaisesRegex(ValueError, "differs from final read"):
            self.verify()

    def test_missing_target(self):
        self.instance.value["x"] = Tag("int", 5)
        with self.assertRaisesRegex(ValueError, "Missing saved block entity"):
            self.verify()
