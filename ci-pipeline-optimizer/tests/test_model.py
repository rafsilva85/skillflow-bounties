from decimal import Decimal as D
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from scripts.plan import estimates, filename, plan, report, seconds


class ModelTests(unittest.TestCase):
    def test_all_small_schedules_preserve_the_inventory_and_runner_cost(self):
        for durations in product((0, 1, 3, 6), repeat=4):
            weights = {str(i): D(t) for i, t in enumerate(durations)}
            result = plan(weights, 4, D(2), D(4), D(4), D(0))
            best = result["selected"]
            included = result["matrix"]["include"]
            self.assertCountEqual([f for group in included for f in group["files"]], weights.keys())
            self.assertEqual(len(included), best["workers"])
            for group, elapsed in zip(included, best["shard_seconds"]):
                self.assertTrue(group["files"])
                self.assertEqual(elapsed, 2 + sum(weights[f] for f in group["files"]))
            for option in result["options"]:
                self.assertEqual(sum(option["shard_seconds"]), option["runner_seconds"])
                self.assertGreaterEqual(option["elapsed_seconds"], result["lower_bound_seconds"])
            feasible = [o for o in result["options"] if o["extra_runner_seconds"] <= 4]
            self.assertEqual(best, min(feasible, key=lambda o: (o["elapsed_seconds"], o["workers"])))

    def test_budget_boundary_uses_exact_decimals(self):
        jobs = dict.fromkeys("abc", D("0.13"))
        result = plan(jobs, 3, D("0.1"), D(0), D("0.2"), D(0))
        self.assertEqual(result["selected"]["workers"], 3)

    def test_order_does_not_break_ties(self):
        def assignment(names):
            return plan(dict.fromkeys(names, D(8)), 3, D(0), D(0), D(0), D(0))["matrix"]
        self.assertEqual(assignment("abcdef"), assignment("fedcba"))

    def test_more_workers_than_files(self):
        small = plan({"a": D(2), "b": D(4)}, 64, D(0), D(0), D(0), D(0))
        self.assertEqual(len(small["options"]), 2)
        self.assertEqual(small["selected"]["workers"], 2)

    def test_supports_namespaces_skips_and_retired_files(self):
        with TemporaryDirectory() as tmp:
            xml = Path(tmp) / "history.xml"
            xml.write_text('<testsuite xmlns="urn:demo">'
                           '<testcase file="gone.py" time="120"/>'
                           '<testcase file="kept.py" time="3.5"/>'
                           '<testcase file="new.py" time="0"><skipped/></testcase>'
                           '</testsuite>', encoding="utf-8")
            weights, missing, estimate = estimates(["new.py", "kept.py"], [xml])
            self.assertEqual(weights, {"new.py": D("3.5"), "kept.py": D("3.5")})
            self.assertEqual(missing, ["new.py"])
            self.assertEqual(estimate, D("3.5"))
            with self.assertRaises(ValueError):
                estimates(["kept.py"], [xml, xml])

    def test_ignores_suite_level_time(self):
        with TemporaryDirectory() as tmp:
            xml = Path(tmp) / "times.xml"
            xml.write_text('<testsuite time="700"><testcase file="a" time=".2"/>'
                           '<testcase file="a" time=".1"/></testsuite>', encoding="utf-8")
            self.assertEqual(report(xml), {"a": D("0.3")})

    def test_paths_do_not_allow_runner_options_or_response_files(self):
        for value in ("-q", "@args", "a\nb", "test/./x", "C:\\tests\\x", "a//x", 0):
            with self.assertRaises(ValueError):
                filename(value)
        self.assertEqual(filename("测试 cases/a.py"), "测试 cases/a.py")

    def test_time_units_are_unambiguous(self):
        for value in ("1ms", "0,1", "1e-99", "-1", "Inf", "0.0000000001"):
            with self.assertRaises(ValueError):
                seconds(value)
