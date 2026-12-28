import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools.protocol import extract_text_vectors as vectors


class CaptureTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.target = Path(folder.name) / "vectors.jsonl"
        self.target.write_bytes(b"previous\n")
        steps = vectors.plan.expected(json.loads(vectors.PLAN.read_text()))
        self.data = dict(scenario=vectors.SCENARIO, server="java-ref", finished=1, error=None, steps=steps)
        for step in steps:
            if step["phase"] != "prelude":
                break
            if step["input"].startswith("time "):
                step["output"] = "The game time is 10 tick(s)"
            else:
                _, rule, value = step["input"].split()
                step["output"] = f"Game rule {rule} is now set to {value}"
        start = step["step"]
        for i, reply in enumerate(vectors.SETUP):
            steps[start + i]["output"] = reply
        self.first = start + 2
        for i in range(self.first, len(steps), 4):
            tell, replace, get, clear = steps[i:i + 4]
            tell["output"] = "No player was found"
            replace["output"] = vectors.REPLACED + "test]"
            get["output"] = vectors.DATA_PREFIX + '"test"'
            clear["output"] = vectors.REPLACED + "Air]"
        case = steps[self.first]["input"].removeprefix(vectors.PREFIX)
        steps[self.first]["output"] = f"Invalid chat component 'bad'...ellraw @a {case}<--[HERE]"
        steps[self.first + 1]["output"] = f"Malformed 'minecraft:custom_name' component: 'bad'...stom_name={case}]<--[HERE]"
        steps[self.first + 2]["output"] = "Found no elements matching Items[0]"

    def reject(self, **changes):
        with self.assertRaises(ValueError):
            vectors.publish(self.data | changes, self.target)
        self.assertEqual(self.target.read_bytes(), b"previous\n")

    def test_complete(self):
        vectors.publish(self.data, self.target)
        rows = list(map(json.loads, self.target.read_text().splitlines()))
        self.assertEqual(len(rows), 171)
        self.assertEqual(rows[0]["error"], "bad")
        self.assertEqual(rows[-1]["encoded"], '"test"')
        inputs = [step["input"][11:] for step in self.data["steps"][self.first::4]]
        self.assertEqual([row["input"] for row in rows], inputs)
        gate = (vectors.ROOT / "pkg/component/text_golden_tests.blood").read_text()
        self.assertEqual(gate.split('r##"', 1)[1].split('"##', 1)[0].splitlines(), inputs)

    def test_plan(self):
        steps = self.data["steps"]
        self.reject(steps=[])
        self.reject(steps=steps[:-4])
        self.reject(steps=steps + steps[-4:])
        self.reject(steps=steps[:-4] + steps[-8:-4])
        self.reject(steps=steps[:-8] + steps[-4:] + steps[-8:-4])
        self.reject(error="aborted")
        self.reject(server="other")
        self.reject(finished=None)
        for i in range(self.first + 4):
            with patch.dict(steps[i], input="wrong"):
                self.reject()

    def test_replies(self):
        steps = self.data["steps"]
        for i in range(self.first + 8):
            with self.subTest(step=i), patch.dict(steps[i], output="unexpected"):
                self.reject()
        for i in (self.first, self.first + 1):
            for part in ("'...", "<--[HERE]", "bad"):
                with patch.dict(steps[i], output=steps[i]["output"].replace(part, "")):
                    self.reject()
        for payload in ("", "truncated", "{partial", '"unterminated'):
            with patch.dict(steps[self.first + 6], output=vectors.DATA_PREFIX + payload):
                self.reject()

    def test_failed_replace(self):
        with patch.object(Path, "replace", side_effect=OSError), self.assertRaises(OSError):
            vectors.publish(self.data, self.target)
        self.assertEqual(self.target.read_bytes(), b"previous\n")
        self.assertEqual(list(self.target.parent.iterdir()), [self.target])
