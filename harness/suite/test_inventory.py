import json
import struct
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from harness.diff.plan import BARRIER_PING
from harness.diff.test_rules import frame, number
from harness.joinkit.bot import Bot
from harness.joinkit.client import SB
from harness.joinkit.decoders import CLIENTBOUND, World
from harness.joinkit.wire import encode_varint
from harness.suite.inventory import missing_actions
from harness.suite.real_client import Client, ClientRunner
from harness.suite.results import hand_matches, verify
from harness.suite.scenario import CONTROL_REPLIES, authored, compile_case


class InventoryInputs(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "probe.jsonl"
        self.rows = [{"kind": "join", "input": "probe", "start": 0},
                     {"kind": "close", "input": ["probe", 0], "start": 1},
                     {"kind": "drop", "input": ["probe", "item"], "start": 2}]
        self.close = frame("play", "c2s", "container_close") | {"t": 1.1, "hex": "1300"}
        self.drop = frame("play", "c2s", "player_action") | {"t": 2.1, "hex": "2905" + "00" * 10}

    def write_trace(self, *frames):
        for packet in frames:
            packet["len"] = len(packet["hex"]) // 2
        records = number(list(frames))
        records[0]["started"] = "1970-01-01T00:00:00+00:00"
        records.append({"type": "end", "frames": len(frames), "errors": []})
        self.path.write_text("".join(json.dumps(row) + "\n" for row in records))

    def failures(self, *frames):
        self.write_trace(*frames)
        return missing_actions(self.path, self.rows, "probe")

    @patch("harness.suite.inventory.registry_entries", return_value={"minecraft:pig": {"protocol_id": 7}})
    def test_interact_requires_the_nearest_visible_target(self, _):
        def update(name, payload):
            raw = encode_varint(CLIENTBOUND["play"].index(name)) + payload
            return frame("play", "s2c", name) | {"hex": raw.hex()}

        def spawn(entity, kind, x):
            return update("add_entity", bytes([entity]) + bytes(16) + bytes([kind])
                          + struct.pack(">ddd", x, 65, 0) + bytes(5))

        self.rows[1:] = [{"kind": "interact", "input": ["probe", "minecraft:pig"], "start": 1}]
        position = frame("play", "c2s", "accept_teleportation") | {
            "hex": (bytes(2) + struct.pack(">dddff", 10, 65, 0, 0, 0)).hex()}
        near, far = spawn(2, 7, 11), spawn(3, 7, 14)
        hit = frame("play", "c2s", "interact") | {"t": 1.1, "hex": "1a02000000"}
        self.assertEqual(self.failures(position, near, far, hit), [])
        self.assertEqual(missing_actions(self.path, self.rows, "probe", target_uuid=bytes(16)), [1])
        self.write_trace(position, near, hit)
        self.assertEqual(missing_actions(self.path, self.rows, "probe", target_uuid=bytes(16)), [])
        self.assertEqual(missing_actions(self.path, self.rows, "probe", target_uuid=bytes(range(16))), [1])
        self.assertEqual(self.failures(position, near, far, update("remove_entities", b"\x01\x02"),
                                       hit | {"hex": "1a03000000"}), [])
        for packets in ((near, hit), (position, hit, near), (position, near), (position, near, hit, hit),
                        (position, spawn(2, 8, 11), hit), (position, spawn(2, 7, float("nan")), hit),
                        (position, near, update("remove_entities", b"\x01\x02"), hit),
                        (position, near, update("respawn", b""), hit)):
            self.assertTrue(self.failures(*packets))
        for raw in ("1a03000000", "1a02010000", "1a02000100", "1a02000001", "1a0200", "1a0200000000", "0002000000"):
            self.assertEqual(self.failures(position, near, far, hit | {"hex": raw}), [1])
        self.rows[1]["kind"] = "attack"
        attack = hit | {"name": "attack", "hex": "0102"}
        swing = hit | {"name": "punch", "hex": "2e", "t": 1.2}
        self.assertEqual(self.failures(position, near, far, attack, swing), [])
        for packets in ((attack,), (swing,), (swing, attack), (attack, attack, swing),
                        (attack | {"hex": "0103"}, swing), (attack | {"hex": "010200"}, swing),
                        (hit, swing), (hit, attack, swing), (attack, swing | {"hex": "2e00"})):
            self.assertEqual(self.failures(position, near, far, *packets), [1])

    def test_setup_hand_needs_the_requested_stack(self):
        prefix = "Probe has the following entity data: "
        stack = '{count:1,Slot:0b,id:"minecraft:stone"}'
        hold = {"hold": ["Probe", "minecraft:stone", 0]}
        empty = {"slot": ["Probe", 0]}
        self.assertTrue(hand_matches(hold, prefix + f"[{stack}]"))
        self.assertTrue(hand_matches(empty, prefix + "[]"))
        self.assertFalse(hand_matches(empty, prefix + f"[{stack}]"))
        for contents in ("", stack + "," + stack, stack.replace("0b", "1b"),
                         stack.replace("stone", "dirt"), stack.replace("count:1", "count:2")):
            self.assertFalse(hand_matches(hold, prefix + f"[{contents}]"))
        for invalid in ("No entity was found", prefix + "{}", prefix + "[{}]", "Other" + prefix + "[]"):
            self.assertFalse(hand_matches(empty, invalid))

    def test_required_once_at_correct_step(self):
        self.assertEqual(self.failures(self.close, self.drop), [])
        self.assertEqual(self.failures(), [1, 2])
        self.assertEqual(self.failures(self.close, self.drop, self.drop), [2])
        self.assertEqual(self.failures(self.close, self.drop | {"t": 1.9}), [1, 2])
        self.assertEqual(self.failures(self.close | {"dir": "s2c"}, self.drop), [1])

    def test_unplanned_actions_fail_even_when_all_expected_packets_arrive(self):
        punch = frame("play", "c2s", "punch") | {"t": 1.2, "hex": "2e"}
        self.assertEqual(self.failures(self.close, punch, self.drop), [1])
        self.assertEqual(self.failures(self.close, self.drop, self.close | {"t": 2.2}), [2])
        self.rows = self.rows[:1]
        self.assertEqual(self.failures(self.drop), [0])
        self.assertEqual(self.failures(punch), [0])
        self.assertEqual(self.failures(), [])

    def test_barrier_bounds_override_packet_time(self):
        ping = frame("play", "c2s", "ping_request", (BARRIER_PING + 1).to_bytes(8, "big"))
        ping["hex"] = "26" + ping["hex"][2:]
        self.assertEqual(self.failures(self.close | {"t": 2.0001}, ping, self.drop), [])
        self.assertEqual(self.failures(self.close, ping, self.drop | {"t": 1.9999}), [])
        self.assertEqual(self.failures(ping, self.close, self.drop), [1, 2])

    def test_click_uses_the_open_menu_and_latest_state(self):
        def update(name, payload):
            raw = encode_varint(CLIENTBOUND["play"].index(name)) + bytes.fromhex(payload)
            return frame("play", "s2c", name) | {"hex": raw.hex()}

        opened = update("open_screen", "05 02 08 0001 41")
        content = update("container_set_content", "05 07 01 00 00")
        changed = update("container_set_slot", "05 08 0000 00")
        closed = update("container_close", "05")
        bot = Bot.__new__(Bot)
        bot.world = World()
        bot.world.containers[5] = {"state": 8}
        packets = []

        def send(name, payload):
            raw = encode_varint(SB["play", name]) + payload
            packets.append(frame("play", "c2s", name) | {"hex": raw.hex(), "t": 1.1})

        bot.send = send
        bot.click(5, 0, 0, 1)
        click, = packets
        self.rows[1:] = [{"kind": "click", "input": ["probe", "open", 0, 0, 1], "start": 1}]
        self.assertEqual(self.failures(opened, content, changed, click), [])
        for frames in [(content, changed, click), (opened, changed, click), (opened, content, click),
                       (opened, content, click, changed), (opened, content, changed, closed, click),
                       (opened, content, changed, opened, click), (opened, content, changed),
                       (opened, content, changed, click, click)]:
            self.assertEqual(self.failures(*frames), [1])
        raw = bytes.fromhex(click["hex"])
        for i in range(len(raw)):
            for bad in (raw[:i], raw[:i] + bytes([raw[i] ^ 1]) + raw[i + 1:]):
                self.assertEqual(self.failures(opened, content, changed, click | {"hex": bad.hex()}), [1])
        for packet in (opened, content, changed):
            original = packet["hex"]
            for n in range(0, len(original), 2):
                packet["hex"] = original[:n]
                self.assertEqual(self.failures(opened, content, changed, click), [1])
            packet["hex"] = original
        self.rows[1]["input"][1] = 5
        self.assertEqual(self.failures(opened, content, changed, click), [])
        self.rows[1]["input"][1] = 6
        self.assertEqual(self.failures(opened, content, changed, click), [1])

    def test_item_and_block_interactions_share_the_player_sequence(self):
        packets = []
        bot = Bot.__new__(Bot)
        bot.position = None

        def send(name, payload=b""):
            if name != "client_tick_end":
                raw = encode_varint(SB["play", name]) + payload
                packets.append(frame("play", "c2s", name) | {"hex": raw.hex(), "t": len(packets) + 1.1})

        bot.send = send
        bot.use_item()
        bot.punch()
        bot.use_on(0, 64, 5)
        bot.dig(0, 64, 5)
        self.rows[1:] = [{"kind": "use_item", "input": "probe", "start": 1},
                         {"kind": "punch", "input": "probe", "start": 2},
                         {"kind": "use_on", "input": ["probe", 0, 64, 5], "start": 3},
                         {"kind": "dig", "input": ["probe", 0, 64, 5], "start": 4}]
        self.assertEqual(self.failures(*packets), [])
        for i, packet in enumerate(packets):
            self.assertEqual(self.failures(*packets[:i], *packets[i+1:]), [i + 1])
        use, punch, block, dig = packets
        for bad in ("0101" + "00" * 8, "0002" + "00" * 8, "00017fc00000" + "00" * 4):
            self.assertEqual(self.failures(use | {"hex": use["hex"][:2] + bad}, punch, block, dig), [1])
        self.assertEqual(self.failures(use, punch, block | {"hex": block["hex"][:-2] + "01"}, dig), [3])
        self.assertEqual(self.failures(use, punch, block, dig | {"hex": dig["hex"][:-2] + "04"}), [4])

    def test_digging_and_hand_actions(self):
        packets = []
        bot = Bot.__new__(Bot)

        def send(name, payload=b""):
            if name == "player_action":
                raw = encode_varint(SB["play", name]) + payload
                packets.append(frame("play", "c2s", name) | {"hex": raw.hex(), "t": 1.1})

        bot.send = send
        for action in range(4):
            bot.sequence_number = 0
            bot.dig(-1, 64, 5, action=action)
            packet = packets[-1]
            self.rows[1:] = [{"kind": "dig", "input": ["probe", -1, 64, 5, action], "start": 1}]
            self.assertEqual(self.failures(packet), [])
            for tail in ("0001", "0100"):
                self.assertEqual(self.failures(packet | {"hex": packet["hex"][:-4] + tail}), [1])
            self.rows[1]["input"][1] = 1
            self.assertEqual(self.failures(packet), [1])
        for name, code in (("swap_hands", 8), ("release_use", 6)):
            bot.player_action(code)
            self.rows[1:] = [{"kind": name, "input": "probe", "start": 1}]
            self.assertEqual(self.failures(packets[-1]), [])
            self.assertEqual(self.failures(packets[-2]), [1])
            self.assertEqual(self.failures(packets[-1] | {"hex": packets[-1]["hex"][:-2] + "01"}), [1])

    def test_wrong_container_or_action(self):
        self.assertEqual(self.failures(self.close | {"hex": "1301"}, self.drop), [1])
        stack = self.drop | {"hex": "2904" + "00" * 10}
        self.assertEqual(self.failures(self.close, stack), [2])
        self.rows[2]["input"][1] = "all"
        self.assertEqual(self.failures(self.close, stack), [])

    @patch("harness.suite.inventory.items", return_value={"minecraft:stone": {"protocol_id": 137}})
    def test_placement_trace(self, _):
        packets = []
        bot = Bot.__new__(Bot)

        def send(name, payload=b""):
            if name != "client_tick_end":
                raw = encode_varint(SB["play", name]) + payload
                packets.append(frame("play", "c2s", name) | {"hex": raw.hex(), "t": 1.1})

        bot.send = send
        bot.hold(137)
        bot.use_on(-1, 64, 5)
        self.rows[1:] = [{"kind": "place", "input": ["probe", "minecraft:stone", -1, 64, 5], "start": 1}]
        self.assertEqual(self.failures(*packets), [])
        self.assertEqual(self.failures(*reversed(packets)), [1])
        for i, packet in enumerate(packets):
            self.assertEqual(self.failures(*packets[:i], *packets[i+1:]), [1])
            for end in range(0, len(packet["hex"]), 2):
                invalid = packet | {"hex": packet["hex"][:end]}
                self.assertEqual(self.failures(*packets[:i], invalid, *packets[i+1:]), [1])
        self.rows[1].update(kind="use_on", input=["probe", -1, 64, 5])
        self.assertEqual(self.failures(packets[-1]), [])
        self.rows[1]["input"][-1] = 6
        self.assertEqual(self.failures(packets[-1]), [1])
        packets.clear()
        bot.hold(137, slot=3, name="Sample")
        self.rows[1].update(kind="hold", input=["probe", "minecraft:stone", 3, "Sample"])
        self.assertEqual(self.failures(*packets), [])
        self.rows[1]["input"][-1] = "Other"
        self.assertEqual(self.failures(*packets), [1])
        self.rows[1].update(kind="slot", input=["probe", 3])
        self.assertEqual(self.failures(packets[-1]), [])
        self.rows[1]["input"][-1] = 4
        self.assertEqual(self.failures(packets[-1]), [1])

    def test_malformed_packets(self):
        for packet, index in ((self.close, 1), (self.drop, 2)):
            raw = packet["hex"]
            for bad in [raw[:i] for i in range(len(raw))] + ["ff" + raw[2:], raw + "00"]:
                with self.subTest(index=index, bad=bad):
                    frames = [self.close, self.drop]
                    frames[index - 1] = packet | {"hex": bad}
                    self.assertEqual(self.failures(*frames), [index])

    def test_same_missing_drop_in_both_lanes(self):
        case = next(spec for spec in authored("fast") if spec[:2] == ("client", "inventory"))
        scenario = compile_case(*case)
        scenario["prelude"] = []
        rows = []
        for i, step in enumerate(scenario["steps"]):
            kind, = step.keys() - {"note", "settle"}
            tick, field = step["note"]
            output = f"The game time is {tick + 42} tick(s)" if field == "clock" else CONTROL_REPLIES.get(field, "ok")
            if kind == "join":
                output = {"spawned": True}
            if field == "inventory":
                count = 3 if tick < 3 else 2
                output = f'probe has the following entity data: [{{Slot:0b,id:"minecraft:apple",count:{count}}}]'
            rows.append(dict(step=i, phase="steps", kind=kind, start=i, input=step[kind], output=output,
                             end_game_time=f"The game time is {42 + tick - (field == 'action')} tick(s)"))
        close = next(r["step"] for r in rows if r["kind"] == "close")
        drop = next(r["step"] for r in rows if r["kind"] == "drop")
        join = next(r["step"] for r in rows if r["kind"] == "join")
        markers = []
        for i in range(join, len(rows)):
            text = f"suite-barrier-{BARRIER_PING + i}".encode()
            raw = b"\x7d\x08\x00\x18" + text + b"\x00"
            markers.append(frame("play", "s2c", "system_chat") | {"hex": raw.hex(), "t": i + 0.2})

        def capture(*actions, barriers=markers):
            self.write_trace(*sorted([*actions, *barriers], key=lambda packet: packet["t"]))

        root = self.path.parent
        for lane in ("java-ref", "coagulate"):
            folder = root / lane
            (folder / "traces").mkdir(parents=True)
            result = dict(server=lane, scenario=scenario["name"], client="vanilla", bots={"probe": {}}, steps=rows)
            (folder / "result.json").write_text(json.dumps(result))
            self.path = folder / "traces/probe.jsonl"
            capture(self.close | {"t": close + 0.1})
        result = verify(root, scenario, [], 0, False)
        self.assertEqual((result["status"], result["step"]), ("fail", drop))
        self.assertIn("inventory_input", result["field"])
        self.assertEqual(result["observations_compared"], 3)
        actions = self.close | {"t": close + 0.1}, self.drop | {"t": drop + 0.1}
        for bad in ([], markers[1:], markers + [markers[-1].copy()],
                    [markers[0] | {"dir": "c2s"}, *markers[1:]],
                    [markers[0] | {"hex": markers[0]["hex"][:-2] + "01"}, *markers[1:]],
                    [markers[0] | {"hex": markers[1]["hex"]}, *markers[1:]]):
            for lane in ("java-ref", "coagulate"):
                self.path = root / lane / "traces/probe.jsonl"
                capture(*actions, barriers=bad)
            failed = verify(root, scenario, [], 0, False)
            self.assertIn(".barrier", failed["field"])
            self.assertLess(failed["observations_compared"], failed["observations_planned"])
        for lane in ("java-ref", "coagulate"):
            self.path = root / lane / "traces/probe.jsonl"
            capture(*actions)
        self.assertEqual(verify(root, scenario, [], 0, False)["status"], "pass")
        scenario["profile"] = "flat-online"
        unauthenticated = verify(root, scenario, [], 0, False)
        self.assertEqual(unauthenticated["observations_compared"], 0)
        self.assertIn(".trace", unauthenticated["field"])

    @patch("harness.suite.real_client.Runner.run", return_value={"steps": []})
    def test_driver_marks_only_vanilla_cases(self, run):
        runner = ClientRunner.__new__(ClientRunner)
        with self.assertRaises(ValueError):
            runner.run({})
        run.assert_not_called()
        self.assertEqual(runner.run({"client": "vanilla"}), {"steps": [], "client": "vanilla"})

    def test_completed_client_step_records_barrier_reply(self):
        runner = ClientRunner.__new__(ClientRunner)
        runner.args = Mock(server="java-ref")
        runner.records = []
        player = Mock(undecoded=[], errors=[], disconnect_reason=None)
        runner.bots = {"probe": player}
        runner.do = Mock(return_value="ok")
        runner.rcon = Mock()
        reply = "The game time is 120 tick(s)"
        runner.rcon.command.return_value = reply
        result = runner.run({"name": "test", "client": "vanilla", "prelude": [],
                             "steps": [{"rcon": "list", "settle": 0}]})
        self.assertIsNone(result["error"])
        player.sync.assert_called_once()
        runner.rcon.command.assert_called_once_with("time query gametime")
        self.assertEqual(result["steps"][0]["end_game_time"], reply)

    def test_client_barrier_requires_a_new_exact_log_entry(self):
        runner = ClientRunner.__new__(ClientRunner)
        player = Client.__new__(Client)
        player.args = Mock(username="probe")
        player.log_path = self.path
        player.alive = Mock(return_value=True)
        player.rcon = runner.rcon = Mock()
        runner.bots = {"probe": player}
        marker = f"suite-barrier-{BARRIER_PING + 7}"
        line = f"[Render thread/INFO]: [CHAT] {marker}\n"
        self.path.write_text(line)
        def reply(command):
            if command == "time query gametime":
                return "The game time is 42 tick(s)"
            self.assertEqual(command, f'tellraw probe "{marker}"')
            with self.path.open("a") as stream:
                stream.write(new_line)

        runner.rcon.command.side_effect = reply
        new_line = line
        result = runner.barrier(7)
        commands = [call.args[0] for call in runner.rcon.command.call_args_list]
        self.assertEqual(commands, ["time query gametime", f'tellraw probe "{marker}"'])
        self.assertEqual(result, "The game time is 42 tick(s)")
        with patch("harness.diff.runner.BARRIER_TIMEOUT", 0.01):
            for new_line in ("", line.replace(marker, marker + "0"), line.replace("[CHAT]", "[CHAT] <probe>")):
                with self.subTest(new_line=new_line), self.assertRaises(TimeoutError):
                    runner.barrier(7)
        player.alive.return_value = False
        with self.assertRaisesRegex(RuntimeError, "exited"):
            runner.barrier(7)

    @patch("harness.suite.real_client.subprocess.run")
    def test_real_keyboard(self, send):
        runner = ClientRunner.__new__(ClientRunner)
        runner.bots = {"probe": Mock()}
        for kind, value, key in (("close", 0, "Escape"), ("drop", "item", "q"), ("drop", "all", "ctrl+q")):
            runner.do(kind, ["probe", value])
            send.assert_called_with(["xdotool", "key", key], check=True, timeout=10)
