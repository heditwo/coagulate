import struct
import unittest
from unittest.mock import patch

from harness.joinkit.wire import encode_varint
from .sound import SOUND_ID, saddle_sounds


class SaddleSounds(unittest.TestCase):
    def test_delayed_equip_requires_one_sound_during_interaction(self):
        records = [{"kind": "join"}, {"kind": "interact"}]
        delayed = "gameplay--saddle-pig-delayed"

        def packet(source=6, x=44, pitch=1.0, step=1):
            raw = encode_varint(SOUND_ID) + encode_varint(887) + struct.pack(">Biiiffq", source, x, 520, 44, 1, pitch, -31)
            return step, {"id": SOUND_ID, "hex": raw.hex()}

        def check(frames, name=delayed):
            with patch("harness.suite.sound.step_frames", return_value=frames), \
                    patch("harness.suite.sound.canon.sound_name", return_value="minecraft:entity.pig.saddle"):
                return saddle_sounds(None, records, name)

        self.assertEqual(check([packet()]), (1, [-31]))
        for frames in ([], [packet(), packet()], [packet(source=5)], [packet(x=45)],
                       [packet(pitch=0.5)], [packet(step=0)]):
            with self.subTest(frames=frames), self.assertRaises(ValueError):
                check(frames)
        for name in ("gameplay--saddle-pig", "gameplay--saddle-pig-audible"):
            self.assertEqual(check([], name), (1, []))
            with self.assertRaises(ValueError):
                check([packet()], name)
