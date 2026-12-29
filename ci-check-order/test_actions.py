"""Synthetic offline tests for the list-jobs adapter."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from from_actions import extract

CHECKS = ["build", "lint", "unit"]


def response(run_id=12345, day=1):
    date = f"2024-04-{day:02d}T"

    def step(name, number, begin, end, result="success"):
        return {"name": name, "number": number, "status": "completed",
                "conclusion": result, "started_at": date + "09:00:" + begin + "-08:00",
                "completed_at": date + "09:00:" + end + "-08:00"}

    job = {"name": "verify", "run_id": run_id, "runner_name": "unrelated",
           "status": "completed", "conclusion": "failure",
           "started_at": date + "17:00:00Z", "completed_at": date + "17:00:05Z",
           "steps": [step("setup", 1, "00", "00"),
                     step("build", 2, "00", "01"),
                     step("lint", 3, "01", "01.500", "failure"),
                     step("unit", 5, "01.500", "01.520", "failure")]}
    return {"total_count": 2, "jobs": [job, {"name": "other", "run_id": run_id}]}


class ActionsTest(unittest.TestCase):
    def cli(self, *inputs, extra=()):
        script = Path(__file__).with_name("from_actions.py")
        args = [sys.executable, str(script), "--job", "verify"]
        for check in CHECKS:
            args.extend(["--check", check])
        args.extend(extra)
        with tempfile.TemporaryDirectory() as folder:
            for index, item in enumerate(inputs):
                path = Path(folder) / f"{index}.json"
                path.write_text(item if isinstance(item, str) else json.dumps(item),
                                encoding="utf-8")
                args.append(str(path))
            return subprocess.run(args, capture_output=True, text=True, check=False)

    def test_minimal_output_and_multiple_failures(self):
        second = response(12346, 2)
        job = second["jobs"][0]
        job.update(run_attempt=1, conclusion="success")
        for step in job["steps"]:
            step["conclusion"] = "success"
        job["steps"][-1]["completed_at"] = job["steps"][-1]["started_at"]
        result = self.cli(response(), second)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), {
            "order": CHECKS, "needs": {}, "runs": [
                {"id": "12345", "ms": [1000, 500, 20], "failed": ["lint", "unit"]},
                {"id": "12346", "ms": [1000, 500, 0], "failed": []}]})

    def test_reject_incomplete_or_ambiguous_history(self):
        for second in [response(12345, 3), response(12346, 1), response(12346, 2),
                       '{"jobs":', '{"jobs": [], "jobs": []}', [], None]:
            with self.subTest(second=second):
                result = self.cli(response(day=2), second)
                self.assertEqual(result.returncode, 2)
                self.assertIn("input 2", result.stderr)
                self.assertNotIn("unrelated", result.stderr)
                self.assertEqual(result.stdout, "")

    def test_duplicate_or_empty_arguments(self):
        for extra in [("--job", "verify"), ("--check", "lint"), ("--check", " ")]:
            with self.subTest(extra=extra):
                self.assertEqual(self.cli(response(), extra=extra).returncode, 2)

    def test_optimizer_limits(self):
        extra = [item for i in range(12) for item in ("--check", str(i))]
        self.assertIn("14 checks", self.cli(response(), extra=extra).stderr)
        self.assertIn("5000 files", self.cli(response(), extra=["file"] * 5000).stderr)
        data = response()
        job = data["jobs"][0]
        job["completed_at"] = job["steps"][-1]["completed_at"] = "2024-04-02T17:00:02Z"
        with self.assertRaisesRegex(ValueError, "24 hours"):
            extract(data, "verify", CHECKS)

    def test_invalid_jobs(self):
        for patch in [dict(name="missing"), dict(run_id=True), dict(run_id=12),
                      dict(status="in_progress"), dict(conclusion="cancelled"),
                      dict(run_attempt=2), dict(completed_at=None), dict(steps=[])]:
            data = response()
            data["jobs"][0].update(patch)
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                extract(data, "verify", CHECKS)

    def test_truncated_or_repeated_jobs(self):
        data = response()
        data["total_count"] = 3
        with self.assertRaises(ValueError):
            extract(data, "verify", CHECKS)
        data["jobs"].append(data["jobs"][0])
        with self.assertRaises(ValueError):
            extract(data, "verify", CHECKS)

    def test_cannot_move_across_unselected_step(self):
        with self.assertRaisesRegex(ValueError, "contiguous"):
            extract(response(), "verify", ["build", "unit"])

    def test_invalid_step_after_a_failure(self):
        for patch in [dict(name="other"), dict(number=3), dict(conclusion="skipped"),
                      dict(status="queued"), dict(completed_at=None),
                      dict(started_at="2024-04-01T17:00:01.499Z"),
                      dict(completed_at="2024-04-01T17:00:01.499Z"),
                      dict(completed_at="2024-04-01T17:00:01.521001Z"),
                      dict(completed_at="2024-04-01T17:00:02"),
                      dict(completed_at="2024-04-01T17:00:09Z"),
                      dict(completed_at="2024-02-30T17:00:02Z")]:
            data = response()
            data["jobs"][0]["steps"][-1].update(patch)
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                extract(data, "verify", CHECKS)

    def test_duplicate_and_reordered_steps(self):
        data = response()
        with self.assertRaises(ValueError):
            extract(data, "verify", CHECKS[::-1])
        steps = data["jobs"][0]["steps"]
        steps.append(steps[-1])
        with self.assertRaises(ValueError):
            extract(data, "verify", CHECKS)


if __name__ == "__main__":
    unittest.main()
