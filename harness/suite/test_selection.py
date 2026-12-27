from argparse import Namespace
import unittest
from unittest.mock import patch

from harness.suite import __main__ as suite, matrix


class SelectedCases(unittest.TestCase):
    def test_block_masks_need_exact_width_and_values(self):
        state = {"pathfindable": [True, False, True], "heightmap_opaque": [False] * 5 + [True]}
        with patch.object(matrix, "generated_tables", return_value=([5], [32])):
            matrix.check_block_masks([state], [0])
            for key in state:
                bits = state[key]
                for bad in (bits[:-1], bits + [False], [not bits[0], *bits[1:]], [int(bits[0]), *bits[1:]]):
                    with self.assertRaisesRegex(ValueError, key):
                        matrix.check_block_masks([state | {key: bad}], [0])

    def test_authored_areas_do_not_load_unrelated_registry_data(self):
        with patch.object(matrix, "registries", side_effect=FileNotFoundError):
            for area in ("worldgen", "review", "redstone", "client"):
                args = Namespace(tier="nightly", area=area, match="*", restart=False,
                                 real_client=area == "client", shards=1, shard=0)
                selected = list(suite.cases(args))
                self.assertTrue(selected)
                self.assertEqual({case[0] for case in selected}, {area})
            for area in (None, "entities", "blocks", "gameplay"):
                with self.assertRaises(FileNotFoundError):
                    next(matrix.generated("nightly", area))

    def test_fast_selection_needs_no_registry_data(self):
        with patch.object(matrix, "registries", side_effect=FileNotFoundError):
            self.assertEqual(list(matrix.generated("fast", "blocks")), [])
            self.assertEqual(list(matrix.generated("fast", "entities")), list(matrix.generated("fast")))
            self.assertEqual(len(list(matrix.generated("fast"))), 1)
