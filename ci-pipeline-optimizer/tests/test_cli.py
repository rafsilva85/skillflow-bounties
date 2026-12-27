"""Exercise the planner as CI would, using only its command-line interface."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from xml.etree import ElementTree as ET


PLAN = Path(__file__).resolve().parents[1] / "scripts" / "plan.py"
A, B, C, D, E = FILES = [f"tests/{name}.py" for name in "abcde"]


def report(*cases):
    suite = ET.Element("testsuite")
    for i, (path, seconds) in enumerate(cases):
        ET.SubElement(suite, "testcase", name=f"case{i}", file=path, time=str(seconds))
    return ET.tostring(suite, encoding="unicode")


# File totals are 12, 10, 7, 4, 1. A must be assigned as one unit.
RUN = report((A, 5), (B, 10), (C, 7), (D, 4), (E, 1), (A, 7))


class PlannerCLI(unittest.TestCase):
    def invoke(self, files=FILES, reports=(RUN,), budget=10, gate=0, saving=None):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "inventory.json").write_text(json.dumps(files), encoding="utf-8")
            cmd = [
                sys.executable, str(PLAN), "--files", "inventory.json",
                "--workers", "3", "--setup", "5", "--gate", str(gate),
                "--extra-budget", str(budget),
            ]
            if saving is not None:
                cmd.extend(["--min-saving", str(saving)])
            for i, xml in enumerate(reports):
                name = f"run-{i}.xml"
                (root / name).write_text(xml, encoding="utf-8")
                cmd.append(name)
            return subprocess.run(cmd, cwd=root, capture_output=True, text=True, timeout=10)

    def check_plan(self, workers, elapsed, runner, files=FILES, **options):
        result = self.invoke(files=files, **options)
        self.assertEqual(result.returncode, 0, result.stderr)
        plan = json.loads(result.stdout)
        selected = plan["selected"]
        self.assertEqual(selected["workers"], workers)
        self.assertEqual(selected["elapsed_seconds"], elapsed)
        self.assertEqual(selected["runner_seconds"], runner)
        shards = plan["matrix"]["include"]
        self.assertCountEqual([s["shard"] for s in shards], range(workers))
        self.assertTrue(all(s["files"] for s in shards))
        self.assertCountEqual([f for s in shards for f in s["files"]], files)
        return plan

    def check_rejected(self, **options):
        result = self.invoke(**options)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertTrue(result.stderr.strip())

    def test_parallel_setup_and_whole_file_assignment(self):
        plan = self.check_plan(3, 17, 49)
        self.assertEqual(plan["unseen"], [])
        groups = [sorted(s["files"]) for s in plan["matrix"]["include"]]
        self.assertCountEqual(groups, [[A], [B, E], [C, D]])

    def test_budget_limits_extra_runner_seconds(self):
        self.check_plan(2, 22, 44, budget=5)
        self.check_plan(1, 39, 39, budget=4)

    def test_gate_breaks_ties_in_favor_of_fewer_workers(self):
        self.check_plan(2, 24, 44, gate=24)
        self.check_plan(1, 45, 39, gate=45)

    def test_minimum_saving_relative_to_serial_run(self):
        self.check_plan(3, 17, 49, saving=22)
        self.check_plan(1, 39, 39, saving=23)

    def test_median_uses_per_run_file_totals(self):
        first = report((A, 13), (B, 9), (C, 7), (D, 4), (E, 1))
        last = report((A, 1), (B, 35), (C, 7), (D, 4), (E, 1))
        self.check_plan(3, 17, 49, reports=(first, RUN, last))

    def test_unseen_file_uses_median_of_observed_files(self):
        # Medians across runs are 12, 10, 7, 4. The estimate for E is 8.5.
        first = report((A, 8), (B, 12), (C, 8), (D, 4))
        last = report((A, 16), (B, 8), (C, 6), (D, 4))
        plan = self.check_plan(1, 46.5, 46.5, budget=0, reports=(first, last))
        self.assertEqual(plan["unseen"], [E])

    def test_rejects_invalid_inventory(self):
        for files in ([], [A, A], [A, ""], [A, "/tmp/b.py"], [A, "../b.py"]):
            with self.subTest(files=files):
                self.check_rejected(files=files)

    def test_rejects_failed_or_errored_runs(self):
        for xml in (RUN.replace("<testsuite>", '<testsuite failures="1">'),
                    RUN.replace("<testsuite>", '<testsuite errors="1">'),
                    RUN.replace("/>", "><failure/></testcase>", 1),
                    RUN.replace("/>", "><error/></testcase>", 1)):
            with self.subTest(xml=xml):
                self.check_rejected(reports=(xml,))

    def test_rejects_unusable_or_unsafe_reports(self):
        for xml in (
            "<testsuite>",
            "<testsuite/>",
            "<!DOCTYPE testsuite>" + RUN,
            '<testsuite><testcase time="2"/></testsuite>',
            report(("tests/other.py", 42)),
            report((A, 4), (B, -1)),
            report((A, "NaN")),
            report((A, "inf")),
        ):
            with self.subTest(xml=xml):
                self.check_rejected(reports=(xml,))


if __name__ == "__main__":
    unittest.main()
