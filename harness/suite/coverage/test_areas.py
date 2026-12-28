import unittest

from harness.suite.coverage.publish import area_counts, owner


class AreaCounts(unittest.TestCase):
    def test_specialized_packages_before_parent_areas(self):
        packages = {
            "light": ["world.level.lighting"],
            "combat": ["world.entity.ai.attributes", "world.item.enchantment.effects",
                       "world.damagesource", "world.food", "world.effect"],
            "datapack": ["commands.functions", "server.packs.resources"],
            "gameplay": ["world.item", "world.level.storage.loot.functions"],
            "blocks": ["world.level.material"],
            "entities": ["world.entity.ai"],
            "commands": ["commands.arguments"],
            "server": ["server.players"],
        }
        for area, names in packages.items():
            for name in names:
                with self.subTest(package=name):
                    self.assertEqual(owner("net.minecraft." + name), area)

    def test_packages_count_once(self):
        values = {"line": {"covered": 3, "missed": 5}, "branch": {"covered": 1, "missed": 9}}
        packages = {f"net.minecraft.{name}": values for name in (
            "world.level.block", "world.level.block.piston", "world.level.redstone",
            "world.level.portal", "network.chat", "network", "networking")}
        totals = {"line": {"covered": 21, "missed": 35}, "branch": {"covered": 7, "missed": 63}}
        result = area_counts(packages, totals)
        self.assertEqual(set(result), {"blocks", "redstone", "codegen", "online", "protocol", "review"})
        self.assertEqual(result["redstone"]["line"], {"covered": 6, "missed": 10})
        self.assertEqual(result["blocks"]["line"]["covered"], 3)
        for metric, counts in values.items():
            for key, value in counts.items():
                self.assertEqual(sum(area[metric][key] for area in result.values()), len(packages) * value)
        totals["line"]["covered"] += 1
        with self.assertRaisesRegex(ValueError, "line.covered"):
            area_counts(packages, totals)

    def test_invalid_counts(self):
        valid = {"method": {"covered": 1, "missed": 1}}
        for invalid in ({}, {"method": None}, {"method": {"covered": 1}},
                        {"method": {"covered": True, "missed": 1}},
                        {"method": {"covered": 1, "missed": 1.0}},
                        {"method": {"covered": -1, "missed": 1}},
                        valid | {"line": {"covered": 0, "missed": 0}}):
            for package, totals in ((valid, invalid), (invalid, valid)):
                with self.subTest(package=package, totals=totals), self.assertRaises(ValueError):
                    area_counts({"net.minecraft.server": package}, totals)
