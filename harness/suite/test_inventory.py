import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from harness.diff import canon
from harness.diff.test_rules import frame, number
from harness.joinkit.bot import Bot
from harness.joinkit.client import SB
from harness.joinkit.wire import encode_varint
from harness.suite.inventory import missing_actions
from harness.diff.runner import BARRIER_PING
from harness.suite.real_client import Client, ClientRunner
from harness.suite.results import verify
from harness.suite.scenario import authored, compile_case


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
        records = number(list(frames))
        records[0]["started"] = "1970-01-01T00:00:00+00:00"
        records.append({"type": "end", "frames": len(frames), "errors": []})
        self.path.write_text("".join(json.dumps(row) + "\n" for row in records))

    def failures(self, *frames):
        self.write_trace(*frames)
        return missing_actions(self.path, self.rows, "probe")

    def test_required_once_at_correct_step(self):
        self.assertEqual(self.failures(self.close, self.drop), [])
        self.assertEqual(self.failures(), [1, 2])
        self.assertEqual(self.failures(self.close, self.drop, self.drop), [2])
        self.assertEqual(self.failures(self.close, self.drop | {"t": 1.9}), [2])
        self.assertEqual(self.failures(self.close | {"dir": "s2c"}, self.drop), [1])

    @unittest.skipUnless(hasattr(canon, "barrier_markers"), "Requires harness barrier markers")
    def test_barrier_bounds_override_packet_time(self):
        ping = frame("play", "c2s", "ping_request", (BARRIER_PING + 1).to_bytes(8, "big"))
        ping["hex"] = "26" + ping["hex"][2:]
        self.assertEqual(self.failures(self.close | {"t": 2.0001}, ping, self.drop), [])
        self.assertEqual(self.failures(self.close, ping, self.drop | {"t": 1.9999}), [])
        self.assertEqual(self.failures(ping, self.close, self.drop), [1])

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
            output = f"The game time is {tick + 42} tick(s)" if field == "clock" else "ok"
            if kind == "join":
                output = {"spawned": True}
            if field == "inventory":
                count = 3 if tick < 3 else 2
                output = f"probe has the following entity data: [{{count: {count}}}]"
            rows.append(dict(step=i, phase="steps", kind=kind, start=i, input=step[kind], output=output,
                             end_game_time=f"The game time is {42 + tick} tick(s)"))
        close = next(r["step"] for r in rows if r["kind"] == "close")
        drop = next(r["step"] for r in rows if r["kind"] == "drop")
        root = self.path.parent
        for lane in ("java-ref", "coagulate"):
            folder = root / lane
            (folder / "traces").mkdir(parents=True)
            result = dict(server=lane, scenario=scenario["name"], client="vanilla", bots={"probe": {}}, steps=rows)
            (folder / "result.json").write_text(json.dumps(result))
            self.path = folder / "traces/probe.jsonl"
            self.write_trace(self.close | {"t": close + 0.1})
        result = verify(root, scenario, [], 0, False)
        self.assertEqual((result["status"], result["step"]), ("fail", drop))
        self.assertIn("inventory_input", result["field"])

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
        if runner.rcon.command.call_args.args == ("time query gametime",):
            self.assertEqual(result["steps"][0]["end_game_time"], reply)
        else:
            runner.rcon.command.assert_called_once_with("seed")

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
            if command == "seed":
                return
            self.assertEqual(command, f'tellraw probe "{marker}"')
            with self.path.open("a") as stream:
                stream.write(new_line)

        runner.rcon.command.side_effect = reply
        new_line = line
        result = runner.barrier(7)
        commands = [call.args[0] for call in runner.rcon.command.call_args_list]
        self.assertIn(commands[0], ("seed", "time query gametime"))
        self.assertEqual(commands[1:], [f'tellraw probe "{marker}"'])
        self.assertEqual(result, None if commands[0] == "seed" else "The game time is 42 tick(s)")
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
