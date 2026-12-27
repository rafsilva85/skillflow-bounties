"""Three-way invariants on individual values and nested fields."""

from itertools import product
import unittest

from scripts.resolve import MISSING, encode, merge_json, merge_text, parse


def unexpected(*args):
    raise AssertionError(args)


class ResolutionTests(unittest.TestCase):
    def test_all_combinations_of_one_key(self):
        # For each scalar and collection including deletion, both sides may
        # agree or just one may differ from base. All other pairs need input.
        values = [MISSING, None, False, True, parse("0"), parse("1"), "", [], {}]
        for old, a, b in product(values, repeat=3):
            objects = [{} if v is MISSING else {"k": v} for v in (old, a, b)]
            calls = []

            def choose(pointer, sides):
                calls.append((pointer, sides))
                return sides[2]

            actual = merge_json(*objects, choose)
            if a == b or b == old:
                self.assertEqual(actual, objects[1])
                self.assertFalse(calls)
            elif a == old:
                self.assertEqual(actual, objects[2])
                self.assertFalse(calls)
            else:
                self.assertEqual(calls, [("/k", (old, a, b))])
                self.assertEqual(actual, objects[2])

    def test_keeps_both_nested_branches_while_applying_one_decision(self):
        old = parse('{"db":{"a":1,"b":2,"c":3},"feature":true}')
        left = parse('{"db":{"a":0,"c":4},"feature":true}')
        right = parse('{"db":{"a":1,"b":2,"c":5},"feature":false}')

        def choose(pointer, sides):
            self.assertEqual(pointer, "/db/c")
            return sides[0]

        result = merge_json(old, left, right, choose)
        self.assertEqual(result, parse('{"db":{"a":0,"c":3},"feature":false}'))

    def test_different_additions_to_one_missing_key_are_not_synthesized(self):
        calls = []
        merge_json({}, {"v": {"a": []}}, {"v": {"b": []}},
                   lambda key, values: calls.append(key))
        self.assertEqual(calls, ["/v"])

    def test_root_and_empty_key_pointers_are_distinct(self):
        calls = []

        def choose(pointer, versions):
            calls.append(pointer)
            return versions[0]

        merge_json(None, "text", [], choose)
        merge_json({"": None}, {"": False}, {"": True}, choose)
        self.assertEqual(calls, ["", "/"])

    def test_exact_decimal_and_large_exponent_survive_output(self):
        left = parse('{"p":0.1234567890123456789012345}')
        right = parse('{"e":1e9999}')
        result = merge_json({}, left, right, unexpected)
        self.assertEqual(encode(result), '{"p": 0.1234567890123456789012345, "e": 1e9999}')

    def test_duplicate_names_and_nonfinite_constants_are_errors(self):
        for text in ('{"v":1,"\\u0076":2}', 'NaN', 'Infinity', '-Infinity'):
            with self.assertRaises(ValueError):
                parse(text)

    def test_stage_order_never_treats_true_as_one(self):
        calls = []
        merge_json(parse('false'), parse('true'), parse('1'),
                   lambda key, values: calls.append(key))
        self.assertEqual(calls, [""])

    def test_clean_text_merge_keeps_each_independent_line(self):
        old = "one\ntwo\nthree\nfour\n"
        actual = merge_text((old, old.replace("one", "1"), old.replace("four", "4")),
                            unexpected)
        self.assertEqual(actual, "1\ntwo\nthree\n4\n")

    def test_no_guessing_newlines(self):
        for text in ("line", "line\r\n"):
            with self.assertRaises(ValueError):
                merge_text(("a\n", text, "b\n"), unexpected)


if __name__ == "__main__":
    unittest.main()
