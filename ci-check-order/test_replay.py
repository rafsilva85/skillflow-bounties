import itertools
import json
import random
import unittest
from pathlib import Path

from replay import Run, analyze, best_order, parse, unique_object


class ReplayTests(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(Path(__file__).with_name("history.json").read_text("utf-8"))

    def test_correlated_checks_and_tradeoff(self):
        report = analyze(self.data, 4)
        self.assertEqual(report["decision"], "trial")
        self.assertEqual(report["recommended"], ["format", "types", "build", "unit", "lint"])
        stats = report["holdout"]
        self.assertEqual((stats["failures"], stats["passing"]), (3, 1))
        self.assertEqual((stats["total_before_ms"], stats["total_after_ms"]), (72000, 34000))
        self.assertEqual([r["saved_ms"] for r in stats["failed_runs"]], [21000, 23000, -6000])

    def test_inclusive_delay_limit(self):
        self.assertEqual(analyze(self.data, 4, 6000)["decision"], "trial")
        self.assertEqual(analyze(self.data, 4, 5999)["recommended"], self.data["order"])

    def test_holdout_never_changes_fitted_order(self):
        initial = analyze(self.data, 4)
        for row in self.data["runs"][-4:]:
            row["failed"] = ["build"]
        result = analyze(self.data, 4)
        self.assertEqual(result["candidate"], initial["candidate"])
        self.assertEqual(result["decision"], "keep")
        self.assertEqual(result["holdout"]["slower"], 4)

    def test_no_failures(self):
        self.assertEqual(analyze(self.data, 1)["reason"], "no held-out failures")
        for row in self.data["runs"]:
            row["failed"] = []
        result = analyze(self.data, 4)
        self.assertEqual(result["reason"], "no training failures")
        self.assertIsNone(result["holdout"]["mean_saved_ms"])

    def test_prerequisites_and_ties(self):
        runs = [Run("x", (10, 20, 1), 4)]
        self.assertEqual(best_order([0, 0, 1], runs), (0, 2, 1))
        self.assertEqual(best_order([0, 1, 2], runs), (0, 1, 2))
        self.assertEqual(best_order([0, 0, 0], [Run("x", (0, 0, 0), 7)]), (0, 1, 2))

    def test_exact_against_exhaustive_replay(self):
        rng = random.Random(317)
        for _ in range(120):
            n = rng.randint(1, 6)
            required = [rng.randrange(1 << i) for i in range(n)]
            runs = [Run(str(k), tuple(rng.randrange(20) for _ in range(n)),
                        rng.randrange(1 << n)) for k in range(rng.randint(1, 10))]

            def valid(order):
                return all(order.index(j) < order.index(i)
                           for i in order for j in order if required[i] & (1 << j))

            def cost(order):
                total = 0
                for run in runs:
                    for check in order:
                        total += run.ms[check]
                        if run.failed & (1 << check):
                            break
                return total

            feasible = filter(valid, itertools.permutations(range(n)))
            self.assertEqual(best_order(required, runs), min(feasible, key=cost))

    def test_invalid_inputs(self):
        for needs in ({"unit": ["unit"]}, {"build": ["unit"]}, {"x": []}, {"unit": "lint"}):
            with self.assertRaises(ValueError):
                parse(dict(self.data, needs=needs))
        for order in (["a"] * 5, [str(i) for i in range(15)], [], ["", "b"]):
            with self.assertRaises(ValueError):
                parse(dict(self.data, order=order))
        for count in (0, True, -1, 11):
            with self.assertRaises(ValueError):
                analyze(self.data, count)
        with self.assertRaises(ValueError):
            analyze(self.data, 1, -1)
        with self.assertRaises(ValueError):
            json.loads('{"a":1,"a":2}', object_pairs_hook=unique_object)

    def test_missing_or_ambiguous_records(self):
        for change in ({"id": "02"}, {"failed": ["unknown"]}, {"failed": ["lint", "lint"]},
                       {"ms": [1]}, {"ms": [0, 1, 2, 3, None]}, {"ms": [True] * 5},
                       {"ms": [-1] * 5}, {"skipped": ["lint"]}):
            rows = self.data["runs"].copy()
            rows[0] = dict(rows[0], **change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                parse(dict(self.data, runs=rows))


if __name__ == "__main__":
    unittest.main()
