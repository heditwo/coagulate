"""Offline checks for the built-in pack startup probes."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from harness.config import render
from harness.diff import parity_packs as packs, parity_schedule
from harness.diff.parity_fixtures import command_steps, flat_steps
from harness.joinkit.wire import Tag
from harness.suite import world_map


def probe(name):
    enabled = ["vanilla"] if name == "vanilla" else ["vanilla", name]
    return {"id": f"data_pack/{name}/load", "registry": "data_pack", "entry": name, "variant": "load",
            "details": {"enabled": enabled, "ticks": [0]}}


class DirectoryPackTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(world_map.data_map, "pack_format", return_value=[1, 0]))
        self.rows = []
        for name, _, details in world_map.directory_packs():
            if "source" not in details:
                continue
            for variant in ("load", "reload", "restart"):
                row = probe("file/" + name)
                row.update(variant=variant, id=f"data_pack/file/{name}/{variant}")
                row["details"].update(details, restart=variant == "restart")
                self.rows.append(row)
        self.enterContext(patch.object(packs, "manifest_probes", return_value=self.rows))

    def test_precedence_before_and_after_reload_and_restart(self):
        batches = parity_schedule.queues([p | {"group": "packs"} for p in self.rows])
        self.assertEqual(sum(map(len, batches.values())), 6)
        for row in self.rows:
            for restarted in ([False, True] if row["variant"] == "restart" else [False]):
                case, owners = packs.scenario([row], restarted=restarted)
                source = row["details"]["source"]
                self.assertNotIn("/", case["name"])
                self.assertEqual(render.read_overrides(case["profile"])["initial-enabled-packs"],
                                 ",".join(row["details"]["enabled"]))
                records = flat_steps(case)
                if not restarted:
                    records[0]["output"] = "The game time is 30 tick(s)"
                result = {"scenario": case["name"], "steps": records, "bots": {}}
                values, = packs.observations(case, owners, result).values()
                self.assertTrue(values["enabled"].endswith(f"[file/{source} (world)]"))
                reads = [r for r in records if r["input"] == "data get storage suite:probe source"]
                self.assertEqual(len(reads), 3 if row["variant"] == "reload" else 2 if restarted else 1)
                for record in reads:
                    self.assertTrue(record["output"].endswith(f'"{source}"'))
                    with patch.dict(record, output="wrong source"), self.assertRaises(ValueError):
                        packs.observations(case, owners, result)

    def test_pack_files_and_typed_storage(self):
        row = self.rows[0]
        details = row["details"]
        out = Path(self.enterContext(TemporaryDirectory()))
        services = {}
        self.assertTrue(packs.mount_packs(services, out, row))
        for server in ("java-ref", "coagulate"):
            root = out / "packs" / server
            world = out / "worlds" / server
            self.assertEqual(services[server]["volumes"],
                             [f"{world}:/data/world", f"{root}:/data/world/datapacks:ro"])
            self.assertTrue((world / "datapacks").is_dir())
            (world / "session.lock").touch(exist_ok=False)
            self.assertEqual(world.stat().st_uid, os.getuid())
            for name, body in details["files"].items():
                self.assertEqual((root / name).read_text(), body)
        self.assertEqual(services["java-ref"]["environment"], {"UID": str(os.getuid()), "GID": str(os.getgid())})
        (out / "world").mkdir()
        (out / "packs/java-ref").rename(out / "world/datapacks")
        value = {"source": Tag("string", details["source"])}
        contents = Tag("compound", {"probe": Tag("compound", value)})
        storage = Tag("compound", {"DataVersion": Tag("int", 5141), "data": Tag("compound", {"contents": contents})})
        with patch.object(packs.anvil, "read_nbt_file", return_value=storage):
            packs.verify_source(out, details)
            with patch.dict(value, source=Tag("string", "wrong")), self.assertRaisesRegex(ValueError, "storage"):
                packs.verify_source(out, details)
            extra = out / "world/datapacks/alpha/extra.mcfunction"
            extra.write_text("say extra")
            with self.assertRaisesRegex(ValueError, "pack files"):
                packs.verify_source(out, details)
            extra.unlink()
            extra.mkdir()
            with self.assertRaisesRegex(ValueError, "pack files"):
                packs.verify_source(out, details)
            extra.rmdir()
            source = out / "world/datapacks/alpha/pack.mcmeta"
            source.rename(out / "copy")
            with self.assertRaisesRegex(ValueError, "pack files"):
                packs.verify_source(out, details)
            source.symlink_to(out / "copy")
            with self.assertRaisesRegex(ValueError, "pack files"):
                packs.verify_source(out, details)
            source.unlink()
            (out / "world/datapacks/alpha/pack.mcmeta").write_text("{}")
            with self.assertRaisesRegex(ValueError, "pack file"):
                packs.verify_source(out, details)
        for name in ("../outside", "/outside"):
            with patch.dict(details, files={name: ""}), self.assertRaisesRegex(ValueError, "path"):
                packs.mount_packs({}, out, row)

    def test_registry_pack_joins_a_player_and_reads_world_start_entries(self):
        details = {key: value for key, _, value in world_map.directory_packs()}["registries"]
        row = probe("file/registries") | {"details": {"enabled": ["vanilla", "file/registries"]} | details}
        self.enterContext(patch.object(packs, "manifest_probes", return_value=[row]))
        case, owners = packs.scenario([row])
        self.assertEqual(render.read_overrides(case["profile"])["initial-enabled-packs"], "vanilla,file/registries")
        records = command_steps(case)
        for record in records:
            record.setdefault("output", None)
        replies = {"summon": "Summoned new Wolf", "variant": 'Wolf has the following entity data: "demo:aaa"',
                   "give": "Gave 1 [Diamond Sword] to Probe", "enchant": "Applied enchantment Zap I to Probe's item",
                   "selected": 'Probe has the following entity data: {components: {"minecraft:enchantments": {"demo:zap": 1}}}',
                   "drop": 'Diamond has the following entity data: {id: "minecraft:diamond"}'}
        for index, (_, _, key) in owners.items():
            records[index]["output"] = replies.get(key, records[index].get("expect", "x"))
        records[0]["output"] = "The game time is 30 tick(s)"
        bot = {"errors": [], "disconnect_reason": None}
        result = {"scenario": case["name"], "steps": records, "bots": {"Probe": bot}}
        self.assertEqual(len(packs.observations(case, owners, result)[row["id"], "live", 0]), 11)
        with patch.dict(records[[i for i, (_, _, k) in owners.items() if k == "drop"][0]], output="Item"):
            with self.assertRaises(ValueError):
                packs.observations(case, owners, result)


class BuiltInPackTest(unittest.TestCase):
    def setUp(self):
        self.rows = [probe(name) for name in ("vanilla", "minecart_improvements", "redstone_experiments", "trade_rebalance")]
        self.enterContext(patch.object(packs, "manifest_probes", return_value=self.rows))

    def test_builtin_packs_keep_default_mounts(self):
        services = {}
        for row in self.rows:
            self.assertFalse(packs.mount_packs(services, None, row))
        self.assertEqual(services, {})

    def test_isolation_and_profiles(self):
        rows = self.rows + [probe("file/unknown"), probe("vanilla") | {"variant": "unknown"}]
        batches = parity_schedule.queues([row | {"group": "packs"} for row in rows])
        self.assertEqual(batches, {"packs/load": [[row] for row in self.rows]})
        for bad in ([], self.rows, rows[-1:], rows[-2:-1], [self.rows[1] | {"details": self.rows[0]["details"]}]):
            with self.assertRaises(ValueError):
                packs.scenario(bad)
        for row in self.rows:
            case, _ = packs.scenario([row])
            expected = render.read_overrides("flat")
            if row["entry"] != "vanilla":
                expected["initial-enabled-packs"] = ",".join(row["details"]["enabled"])
            self.assertEqual(render.read_overrides(case["profile"]), expected)

    def test_both_lists_and_flush_required(self):
        for row in self.rows:
            case, owners = packs.scenario([row])
            records = flat_steps(case)
            records[0]["output"] = "The game time is 30 tick(s)"
            result = {"scenario": case["name"], "steps": records, "bots": {}}
            reads = packs.observations(case, owners, result)
            values = reads[row["id"], "live", 0]
            self.assertEqual(values["available"], "There are no more data packs available")
            self.assertIn("[vanilla (built-in)]", values["enabled"])
            if row["entry"] != "vanilla":
                self.assertTrue(values["enabled"].endswith(f", [{row['entry']} (feature)]"))
            for record in records:
                with patch.dict(record, {"output": "wrong"}), self.assertRaises(ValueError):
                    packs.observations(case, owners, result)

    def test_reload_must_finish_before_listing_packs(self):
        row = probe("vanilla") | {"id": "data_pack/vanilla/reload", "variant": "reload"}
        self.rows.append(row)
        case, owners = packs.scenario([row])
        records = flat_steps(case)
        records[0]["output"] = "The game time is 30 tick(s)"
        result = {"scenario": case["name"], "steps": records, "bots": {}}
        reload = records[min(owners) - 1]
        self.assertEqual(reload["input"], "reload")
        self.assertEqual(reload["output"], "Reloading!")
        self.assertEqual(len(packs.observations(case, owners, result)), 1)
        for bad in ("", "Reloading!Reload failed; keeping old data"):
            with patch.dict(reload, output=bad), self.assertRaises(ValueError):
                packs.observations(case, owners, result)
        del records[min(owners) - 1]
        with self.assertRaises(ValueError):
            packs.observations(case, owners, result)

    def test_restart_checks_persisted_rules_without_reapplying_them(self):
        row = probe("vanilla") | {"id": "data_pack/vanilla/restart", "variant": "restart"}
        self.rows.append(row)
        case, owners = packs.scenario([row], restarted=True)
        self.assertEqual(case["prelude"], [])
        records = flat_steps(case)
        result = {"scenario": case["name"], "steps": records, "bots": {}}
        self.assertEqual(list(packs.observations(case, owners, result)), [(row["id"], "reload", 0)])
        self.assertEqual([r["input"] for r in records[:4]], ["gamerule spawn_mobs", "gamerule respawn_radius",
                                                              "gamerule advance_weather", "gamerule random_tick_speed"])
        for record in records[:4]:
            with patch.dict(record, output="Game rule random_tick_speed is currently set to 3"), self.assertRaises(ValueError):
                packs.observations(case, owners, result)
        with self.assertRaises(ValueError):
            packs.scenario([self.rows[0]], restarted=True)

    def test_bad_restart_record_keeps_both_save_errors(self):
        from harness.diff import compare_runs, parity_block_entities

        row = probe("vanilla") | {"id": "data_pack/vanilla/restart", "variant": "restart"}
        self.rows.append(row)
        out = Path(self.enterContext(TemporaryDirectory()))
        (out / "cases").mkdir()
        lanes = {"java-ref": {}, "coagulate": {}}
        diffs = []

        def restart(server, env, path, folder):
            lane = folder / server
            lane.mkdir()
            (lane / "result.json").write_text('{"server":"wrong","server":"' + server + '"}')

        with (patch.object(parity_block_entities, "restart_lane", side_effect=restart),
              patch.object(packs, "verify_save", side_effect=ValueError("wrong saved data packs")),
              patch.object(compare_runs, "compare_scenario", return_value={"diffs": []})):
            packs.restart_batch([row], out, {}, lanes, diffs)
        for server, reads in lanes.items():
            self.assertEqual(reads, {})
            self.assertEqual([d["error"] for d in diffs if d["server"] == server],
                             ["Duplicate field in JSON", "wrong saved data packs"])

        version = Tag("int", 5141)
        book = {"Enabled": packs.strings(["vanilla"]), "Disabled": packs.strings(sorted(set(packs.BUILT_INS) - {"vanilla"}))}
        level = Tag("compound", {"Data": Tag("compound", {"DataVersion": version, "DataPacks": Tag("compound", book)})})
        values = {"minecraft:spawn_mobs": Tag("byte", 0), "minecraft:advance_weather": Tag("byte", 0),
                  "minecraft:respawn_radius": Tag("int", 0), "minecraft:random_tick_speed": Tag("int", 0)}
        rules = Tag("compound", {"DataVersion": version, "data": Tag("compound", values)})
        files = {"world/level.dat": level, "world/data/minecraft/game_rules.dat": rules}
        with patch.object(packs.anvil, "read_nbt_file", side_effect=lambda path, typed: files[str(path)]):
            packs.verify_save(Path("."), row)
            for name, value in values.items():
                for bad in (None, Tag("long", 0), Tag(value.type, 1)):
                    with patch.dict(values, {name: bad}), self.assertRaisesRegex(ValueError, name.split(":")[1]):
                        packs.verify_save(Path("."), row)

    def test_saved_feature_order_is_compared_independently_of_pack_order(self):
        from harness.diff.parity_map import batch_report

        row = self.rows[2] | {"pos": [0, 0, 0]}
        enabled = row["details"]["enabled"]
        book = {"Enabled": packs.strings(enabled), "Disabled": packs.strings(sorted(set(packs.BUILT_INS) - set(enabled)))}
        data = {"DataVersion": Tag("int", 5141), "DataPacks": Tag("compound", book)}
        root = Tag("compound", {"Data": Tag("compound", data)})
        saved = ["minecraft:redstone_experiments", "minecraft:vanilla"]
        key = row["id"], "live", 0

        def lane(order):
            data["enabled_features"] = packs.strings(order)
            reads = {key: {}}
            with patch.object(packs.anvil, "read_nbt_file", return_value=root):
                packs.verify_save(Path("."), row, reads)
            return reads

        reference = lane(saved)
        self.assertEqual(reference[key]["enabled_features"], saved)
        for order, status in ((saved, "pass"), (saved[::-1], "fail")):
            report = batch_report([row], {"java-ref": reference, "coagulate": lane(order)}, [])
            self.assertEqual(report["parity"][0]["status"], status)
        with self.assertRaisesRegex(ValueError, "feature flags"):
            lane([saved[0], saved[0]])

    def test_typed_saved_pack_order_and_default_feature_omission(self):
        def names(*items):
            return Tag("list", [Tag("string", item) for item in items], "string")

        version = Tag("int", 5141)
        enabled = names("vanilla", "trade_rebalance")
        disabled = names("minecart_improvements", "redstone_experiments")
        features = names("minecraft:vanilla", "minecraft:trade_rebalance")
        book = {"Enabled": enabled, "Disabled": disabled}
        data = {"DataVersion": version, "DataPacks": Tag("compound", book), "enabled_features": features}
        root = Tag("compound", {"Data": Tag("compound", data)})
        with patch.object(packs.anvil, "read_nbt_file", return_value=root):
            def verify():
                packs.verify_save(Path("."), self.rows[-1])
            verify()
            for key, value in book.items():
                for bad in (Tag("list", value.value, "int"), Tag("list", value.value[::-1], "string"),
                            names("vanilla"), names("vanilla", "vanilla")):
                    with patch.dict(book, {key: bad}), self.assertRaises(ValueError):
                        verify()
            for bad in ({"DataVersion": Tag("long", 5141)}, {"enabled_features": names("minecraft:vanilla")},
                        {"enabled_features": names("minecraft:vanilla", "minecraft:minecart_improvements")}):
                with patch.dict(data, bad), self.assertRaises(ValueError):
                    verify()
            del data["enabled_features"]
            with self.assertRaises(ValueError):
                verify()
            book.update(Enabled=names("vanilla"), Disabled=names("minecart_improvements", "redstone_experiments",
                                                                 "trade_rebalance"))
            packs.verify_save(Path("."), self.rows[0])
            data["enabled_features"] = names("minecraft:vanilla")
            with self.assertRaises(ValueError):
                packs.verify_save(Path("."), self.rows[0])
