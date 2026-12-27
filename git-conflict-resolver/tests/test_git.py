"""Exercise the public CLI against disposable Git indexes and a real merge."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


CLI = Path(__file__).resolve().parents[1] / "scripts" / "resolve.py"


class GitIntegrationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.repo = self.root / "test repo"
        self.repo.mkdir()
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env.update(
            HOME=temp.name, XDG_CONFIG_HOME=temp.name, GIT_CONFIG_NOSYSTEM="1",
            GIT_CONFIG_GLOBAL=os.devnull, GIT_AUTHOR_NAME="Test", GIT_COMMITTER_NAME="Test",
            GIT_AUTHOR_EMAIL="test@example.invalid", GIT_COMMITTER_EMAIL="test@example.invalid",
            PYTHONDONTWRITEBYTECODE="1",
        )
        self.git("init", "-q", "-b", "left")

    def git(self, *args, data=None, code=0):
        proc = subprocess.run(
            ["git", *args], cwd=self.repo, env=self.env, input=data, capture_output=True,
        )
        self.assertEqual(proc.returncode, code, (args, proc.stderr))
        return proc.stdout

    def stages(self, path, blobs, modes=("100644",) * 3):
        """Install the supplied stages using NUL-delimited paths. None omits a stage."""
        entries = []
        for stage, (blob, mode) in enumerate(zip(blobs, modes), 1):
            if blob is None:
                continue
            oid = self.git("hash-object", "-w", "--stdin", data=blob).strip().decode()
            entries.append(f"{mode} {oid} {stage}\t{path}\0".encode())
        self.git("update-index", "-z", "--index-info", data=b"".join(entries))
        target = self.repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"uncommitted manual edits\n")

    def state(self):
        files = {
            p.relative_to(self.repo): p.read_bytes()
            for p in self.repo.rglob("*")
            if ".git" not in p.relative_to(self.repo).parts and p.is_file()
        }
        return (self.repo / ".git" / "index").read_bytes(), files

    def resolve(self, path, *, review=None, emit=False, code=0):
        args = [sys.executable, CLI, "--repo", self.repo]
        if review is not None:
            decisions = self.root / "review.json"
            decisions.write_text(json.dumps(review), encoding="utf-8")
            args.extend(["--review", decisions])
        if emit:
            args.append("--emit")
        before = self.state()
        proc = subprocess.run(
            [*args, "--", path], cwd=self.root, env=self.env, capture_output=True,
        )
        self.assertEqual(self.state(), before)
        self.assertEqual(proc.returncode, code, (proc.stdout, proc.stderr))
        if emit:
            if code:
                self.assertEqual(proc.stdout, b"")
            return proc.stdout
        if code == 2:
            return
        report = json.loads(proc.stdout)
        self.assertEqual(report["status"], "resolved" if not code else "needs_review")
        if code:
            self.assertNotIn("candidate", report)
            self.assertTrue(report["conflicts"])
        return report

    def test_real_merge_independent_json_fields(self):
        path = "plan.json"

        def commit(price, color):
            text = json.dumps({"price": price, "color": color}) + "\n"
            (self.repo / path).write_text(text, encoding="utf-8")
            self.git("add", "--", path)
            self.git("commit", "-qm", "edit plan")

        commit(5, "red")
        self.git("branch", "right")
        commit(7, "red")
        self.git("checkout", "-q", "right")
        commit(5, "blue")
        self.git("checkout", "-q", "left")
        self.git("merge", "--no-edit", "right", code=1)
        expected = {"price": 7, "color": "blue"}
        self.assertEqual(self.resolve(path)["candidate"], expected)
        self.assertEqual(json.loads(self.resolve(path, emit=True)), expected)

    def test_literal_path_and_atomic_array(self):
        path = "-plans [a]/预算\t2025.json"
        self.stages("-plans a/预算\t2025.json", [b"{}"] * 3)
        self.stages(path, [b'{"a/b~":[0,0]}', b'{"a/b~":[1,0]}', b'{"a/b~":[0,2]}'])
        review = self.resolve(path, code=1)["review"]
        self.assertEqual(review["choices"], {"/a~1b~0": None})
        self.resolve(path, code=1, emit=True)
        review["choices"]["/a~1b~0"] = "stage3"
        result = self.resolve(path, review=review, emit=True)
        self.assertEqual(json.loads(result), {"a/b~": [0, 2]})

    def test_delete_and_null_are_distinct_choices(self):
        path = "record.json"
        self.stages(path, [b'{"price":5}', b'{}', b'{"price":null}'])
        report = self.resolve(path, code=1)
        review = report["review"]
        self.assertEqual(review["choices"], {"/price": None})
        conflict, = report["conflicts"]
        self.assertEqual(conflict["stage2"], {"present": False})
        self.assertEqual(conflict["stage3"], {"present": True, "value": None})
        for choice, expected in (("stage2", {}), ("stage3", {"price": None}), ("base", {"price": 5})):
            with self.subTest(choice=choice):
                review["choices"]["/price"] = choice
                self.assertEqual(self.resolve(path, review=review)["candidate"], expected)

    def test_stale_review_cannot_emit(self):
        path = "cost.json"
        blobs = [b'{"price":1}', b'{"price":2}', b'{"price":3}']
        self.stages(path, blobs)
        review = self.resolve(path, code=1)["review"]
        self.assertTrue(review["snapshot"])
        review["choices"]["/price"] = "stage2"
        self.stages("copy.json", blobs)
        self.resolve("copy.json", code=2, review=review, emit=True)
        self.stages(path, [*blobs[:2], b'{"price":4}'])
        self.resolve(path, code=2, review=review, emit=True)

    def test_disjoint_text_emits_both_edits(self):
        path = "changes.txt"
        self.stages(path, [
            b"before\nmiddle\nafter\n",
            b"left\nmiddle\nafter\n",
            b"before\nmiddle\nright\n",
        ], ("100755",) * 3)
        self.assertEqual(self.resolve(path, emit=True), b"left\nmiddle\nright\n")

    def test_two_text_hunks_require_separate_decisions(self):
        path = "note.txt"
        gap = "".join(f"line {i}\n" for i in range(15))
        versions = [f"{v} start\n{gap}{v} end\n".encode() for v in ("base", "left", "right")]
        self.stages(path, versions)
        review = self.resolve(path, code=1)["review"]
        self.assertEqual(review["choices"], {"hunk:1": None, "hunk:2": None})
        review["choices"] = {"hunk:1": "stage2", "hunk:2": "stage3"}
        for invalid in (
            {"hunk:1": "stage2"},
            {**review["choices"], "hunk:2": None},
            {**review["choices"], "hunk:2": "both"},
            {**review["choices"], "hunk:3": "base"},
        ):
            with self.subTest(choices=invalid):
                self.resolve(path, review={**review, "choices": invalid}, code=2, emit=True)
        expected = f"left start\n{gap}right end\n"
        self.assertEqual(self.resolve(path, review=review)["candidate"], expected)
        self.assertEqual(self.resolve(path, review=review, emit=True), expected.encode())

    def test_unsupported_inputs_cannot_emit(self):
        blobs = [b"one\n", b"two\n", b"three\n"]
        bad_inputs = {
            "missing-base.txt": [None, *blobs[1:]],
            "missing-stage2.txt": [blobs[0], None, blobs[2]],
            "missing-stage3.txt": [*blobs[:2], None],
            "package-lock.json": [b"{}"] * 3,
            "bad.json": [b"{", b"{}", b"{}"],
            "duplicate.json": [b"{}", b'{"a":1,"a":2}', b"{}"],
            "binary.txt": [*blobs[:2], b"three\0\n"],
            "invalid-utf8.txt": [*blobs[:2], b"\xff\n"],
            "crlf.txt": [*blobs[:2], b"three\r\n"],
            "no-newline.txt": [*blobs[:2], b"three"],
            "markers.txt": [b"<<<<<<< HEAD\n", *blobs[1:]],
        }
        for path, versions in bad_inputs.items():
            with self.subTest(path=path):
                self.stages(path, versions)
                self.resolve(path, code=2, emit=True)
        for modes in (("100644", "100755", "100644"), ("120000",) * 3):
            with self.subTest(modes=modes):
                path = f"mode-{modes[1]}.txt"
                self.stages(path, blobs, modes)
                self.resolve(path, code=2, emit=True)


if __name__ == "__main__":
    unittest.main()
