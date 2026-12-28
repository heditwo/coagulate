"""Tests for the screenshot comparison (harness.vanilla_client.compare). No Pillow needed."""

import unittest

from harness.vanilla_client.compare import compare_pixels, similar

SIZE = (64, 64)
SKY, GRASS = (170, 200, 255), (82, 107, 66)


class Picture:
    """Pixel access object like PIL's: sky above the horizon row, grass below, with a pattern."""

    def __init__(self, grass=GRASS, sky=SKY, changed: dict | None = None):
        self.grass, self.sky, self.changed = grass, sky, changed or {}

    def __getitem__(self, xy):
        if xy in self.changed:
            return self.changed[xy]
        x, y = xy
        if y < 16:
            return self.sky
        shade = (x * 7 + y * 3) % 9
        return tuple(max(0, v - shade) for v in self.grass)


def check(a: Picture, b: Picture) -> dict:
    result = compare_pixels(a, b, SIZE, 40, 6.0)[0]
    result["similar"] = similar(result)
    return result


class CompareTest(unittest.TestCase):
    def test_same(self):
        self.assertTrue(check(Picture(), Picture())["similar"])

    def test_tint_over_the_whole_ground_fails(self):
        """The grass tint difference seen in client run 20261226T232819Z: small per pixel, large in area."""
        result = check(Picture(), Picture(grass=(84, 110, 52)))
        self.assertFalse(result["similar"])
        self.assertEqual(result["changed_fraction"], 0.0)
        self.assertGreater(result["changed_tile_fraction"], 0.9)

    def test_sky_and_clouds_are_masked(self):
        clouds = {(x, y): (240, 240, 245) for x in range(10, 30) for y in range(2, 6)}
        self.assertTrue(check(Picture(), Picture(sky=(160, 190, 250), changed=clouds))["similar"])

    def test_one_wrong_block_fails(self):
        block = {(x, y): (120, 90, 60) for x in range(20, 36) for y in range(32, 48)}
        result = check(Picture(), Picture(changed=block))
        self.assertFalse(result["similar"])

    def test_size_difference_fails(self):
        self.assertFalse(similar({"same_size": False}))

    def test_no_ground_or_contradictory_counts_cannot_pass(self):
        self.assertFalse(check(Picture(grass=SKY), Picture(grass=SKY))["similar"])
        result = check(Picture(), Picture())
        for change in ({"tiles": 0}, {"changed_tiles": True}, {"changed_tiles": 1},
                       {"masked_fraction": 1}, {"changed_fraction": -1}, {"changed_fraction": False}):
            self.assertFalse(similar(result | change))


if __name__ == "__main__":
    unittest.main()
