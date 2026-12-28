import sys
import unittest

from .records import read_json, same_input


class ReadJson(unittest.TestCase):
    def test_nested_escaped_duplicate_keys_are_rejected(self):
        documents = (
            r'{"outer":{"\u0061":1,"a":2}}',
            r'{"outer":[{"x":1,"\u0078":1}]}',
            r'{"\u0061":{"inner":true,"\u0069nner":false}}',
            r'[{"nested":{"\u006bey":null,"key":null}}]',
        )
        for document in documents:
            with self.subTest(document=document), self.assertRaisesRegex(ValueError, "Duplicate field"):
                read_json(document)
        self.assertEqual(read_json(r'{"\u0061":1,"b":{"\u0078":2}}'), {"a": 1, "b": {"x": 2}})

    def test_finite_float_boundaries_and_exponent_overflow(self):
        self.assertEqual(read_json("1.7976931348623157e308"), sys.float_info.max)
        self.assertEqual(read_json("-1.7976931348623157e308"), -sys.float_info.max)
        self.assertEqual(read_json("5e-324"), 5e-324)
        values = read_json("[0.0,-0.0,1e308,1.7976931348623157e308,5e-324]")
        self.assertTrue(all(isinstance(value, float) for value in values))
        for token in ("1e309", "1E309", "1e+309", "-1e309", "1.8e308",
                      "[-1e309]", r'{"nested":{"value":1e309}}', "NaN", "Infinity", "-Infinity"):
            with self.subTest(token=token), self.assertRaisesRegex(ValueError, "Non-finite number"):
                read_json(token)


class SameInput(unittest.TestCase):
    def test_nested_float_zero_preserves_sign(self):
        negative = read_json('{"input":[-0.0]}')
        positive = read_json('{"input":[0.0]}')
        self.assertTrue(same_input(negative, read_json('{"input":[-0e0]}')))
        self.assertFalse(same_input(negative, positive))
        self.assertFalse(same_input(positive, negative))

    def test_recursive_type_equality(self):
        base = {"flag": True, "count": 1, "ratio": 1.0, "none": None,
                "items": [{"value": [1, 2.0, "3"]}]}
        changed = (
            {"flag": 1},
            {"count": True},
            {"ratio": 1},
            {"none": False},
            {"items": [{"value": [1, 2, "3"]}]},
            {"items": [{"value": [1, 2.0, 3]}]},
            {"items": ({"value": [1, 2.0, "3"]},)},
        )
        self.assertTrue(same_input(base, dict(base)))
        for change in changed:
            other = base | change
            with self.subTest(change=change):
                self.assertFalse(same_input(base, other))
                self.assertFalse(same_input(other, base))

    def test_recursive_ordering_and_structure(self):
        planned = {"outer": [{"a": [1, 2]}, {"b": {"x": 3, "y": 4}}]}
        reordered_dict = {"outer": [{"a": [1, 2]}, {"b": {"y": 4, "x": 3}}]}
        self.assertTrue(same_input(reordered_dict, planned))
        for actual in (
            {"outer": [{"a": [2, 1]}, {"b": {"x": 3, "y": 4}}]},
            {"outer": [{"b": {"x": 3, "y": 4}}, {"a": [1, 2]}]},
            {"outer": [{"a": [1]}, {"b": {"x": 3, "y": 4}}]},
            {"outer": [{"a": [1, 2]}, {"b": {"x": 3}}]},
            {"outer": [{"a": [1, 2]}, {"b": {"x": 3, "z": 4}}]},
            {"outer": [{"a": [1, 2]}, {"b": {"x": 3, "y": 4}}, {}]},
        ):
            with self.subTest(actual=actual):
                self.assertFalse(same_input(actual, planned))
                self.assertFalse(same_input(planned, actual))


if __name__ == "__main__":
    unittest.main()
