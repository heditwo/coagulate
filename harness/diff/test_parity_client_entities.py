"""Controls for client entity identity, positioning and frozen clocks."""

import unittest
from unittest.mock import patch
from uuid import UUID

from harness.diff import parity_client_entities as client, parity_lab, parity_map, plan, snbt
from harness.joinkit.wire import Tag
from harness.joinkit.wire import encode_varint
from harness.suite.saved import component_value


class ClientEntityTest(unittest.TestCase):
    def setUp(self):
        self.row = {"id": "entity_type/player/player", "registry": "entity_type", "entry": "minecraft:player",
                    "class": "Player", "variant": "player", "pos": [400, 65, 176],
                    "details": {"seed": 123456789, "ticks": [0, 1, 4, 20], "tag": "parity_161",
                                "client": True, "nbt": None}}
        self.data = ('{Pos:[400.5d,65.0d,176.5d],Motion:[0.0d,0.0d,0.0d],Rotation:[0.0f,0.0f],'
                     'UUID:[I;1,-2,3,4],Tags:["parity_161"],Dimension:"minecraft:overworld"}')
        manifest = patch.object(client, "manifest_probes", return_value=[self.row])
        manifest.start()
        self.addCleanup(manifest.stop)

    def lane(self):
        scenario, owners, observe = parity_lab.prepare([self.row])
        steps = plan.expected(scenario)
        clock = 120
        for step in steps:
            step["output"] = step.get("expect")
            if str(step["input"]).startswith("tick step "):
                clock += int(step["input"].split()[-1])
            if step["input"] == "time query gametime":
                step["output"] = f"The game time is {clock} tick(s)"
            if step["step"] in owners:
                step["end_game_time"] = f"The game time is {clock} tick(s)"
                step["output"] = "Probe has the following entity data: " + self.data
        result = {"scenario": scenario["name"], "steps": steps,
                  "bots": {"Probe": {"errors": [], "disconnect_reason": None}}}
        return [steps[i] for i in owners], lambda: observe(scenario, owners, result)

    def test_player_windows(self):
        queries, observe = self.lane()
        self.assertEqual(list(observe()), parity_map.planned_reads(self.row))
        queries[1]["end_game_time"] = queries[0]["end_game_time"]
        with self.assertRaisesRegex(ValueError, "window"):
            observe()

    def test_wrong_identity_position_or_tag_fails(self):
        for old, new in (("Probe", "Other"), ("400.5d", "401.5d"), ("parity_161", "other"), ("3,4]", "3,5]")):
            queries, observe = self.lane()
            queries[-1]["output"] = queries[-1]["output"].replace(old, new)
            with self.assertRaises(ValueError):
                observe()

    def test_requires_one_original_manifest_row(self):
        for rows in ([], [self.row, self.row], [dict(self.row, pos=[0, 65, 0])],
                     [dict(self.row, details=self.row["details"] | {"client": 1})]):
            with self.assertRaises(ValueError):
                client.scenario(rows)

    def test_login_and_saved_player_must_match_live_identity(self):
        data = snbt.parse(self.data)
        profile = UUID(hex="00000001fffffffe0000000300000004")
        saved = component_value(data).value
        saved["Pos"] = Tag("list", [Tag("double", v) for v in (400.5, 65., 176.5)], "double")
        client.check_player(profile, data, saved)
        with self.assertRaisesRegex(ValueError, "login"):
            client.check_player(UUID(int=1), data, saved)
        for key in ("UUID", "Tags", "Pos", "Dimension"):
            with self.assertRaisesRegex(ValueError, key):
                client.check_player(profile, data, saved | {key: Tag("string", "bad")})

    def test_hook_must_belong_to_player_and_match_cast(self):
        packet = client.decoders.CLIENTBOUND["play"].index("add_entity")
        identity = UUID(hex="00000001fffffffe0000000300000004")
        steps = [{"kind": "hold"}, {"kind": "use_item"}]

        def spawn(step=1, owner=7, uuid=identity):
            raw = encode_varint(packet) + encode_varint(8) + uuid.bytes + encode_varint(123)
            raw += bytes(28) + encode_varint(owner)
            return step, {"id": packet, "hex": raw.hex()}

        registry = {"minecraft:fishing_bobber": {"protocol_id": 123}}
        with patch.object(client.inventory, "registry_entries", return_value=registry), \
                patch.object(client, "step_frames") as frames:
            frames.return_value = [spawn()]
            client.check_hook(None, steps, 7, snbt.parse(self.data))
            for bad in ([], [spawn(), spawn()], [spawn(0)], [spawn(owner=8)], [spawn(uuid=UUID(int=2))]):
                frames.return_value = bad
                with self.assertRaises(ValueError):
                    client.check_hook(None, steps, 7, snbt.parse(self.data))
