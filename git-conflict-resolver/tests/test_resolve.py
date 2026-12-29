"""Exercise the CLI on disposable local repositories and synthetic notebooks."""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "resolve.py"


def code(key, source, output=None):
    return {"id": key, "cell_type": "code",
            "execution_count": None if output is None else 1,
            "outputs": [] if output is None else [
                {"output_type": "stream", "name": "stdout", "text": [output]}],
            "metadata": {}, "source": source}


def book(*cells, metadata=None, indent=None):
    return json.dumps({"nbformat": 4, "nbformat_minor": 5, "metadata": metadata or {},
                       "cells": cells}, indent=indent).encode()


class CLI(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name)
        self.out = self.tmp / "candidate"

    def cli(self, action="plan", *args, fails=False):
        cmd = [sys.executable, "-I", "-B", str(SCRIPT), action, *self.options, *args]
        run = subprocess.run(cmd, cwd=self.tmp, capture_output=True)
        self.assertEqual(run.returncode, 2 if fails else 0, run.stderr)
        if fails:
            self.assertFalse(run.stdout)
            self.assertNotIn(b"Traceback", run.stderr)
            return run.stderr
        return json.loads(run.stdout)

    def render(self, *picks):
        plan = self.cli("plan", *picks)
        self.assertEqual(plan["needed"], [])
        result = self.cli("render", "--review", plan["review"], *picks, "--out", self.out)
        self.assertEqual(plan["candidate_sha256"], result["candidate_sha256"])
        return self.out.read_bytes()


class NotebookTests(CLI):
    def snapshots(self, *versions):
        files = [self.tmp / (name + ".ipynb") for name in ("base", "ours", "theirs")]
        for path, data in zip(files, versions):
            path.write_bytes(data)
        self.options = ["--snapshots", *files]
        return files

    def test_git_silently_keeps_old_result_in_either_direction(self):
        versions = [book(code("demo", ["print(7)"]), indent=2),
                    book(code("demo", ["print(8)"]), indent=2),
                    book(code("demo", ["print(7)"], "7\n"), indent=2)]
        for i, j in [(1, 2), (2, 1)]:
            base, ours, theirs = self.snapshots(versions[0], versions[i], versions[j])
            merged = subprocess.check_output(["git", "merge-file", "-p", ours, base, theirs],
                                             cwd=self.tmp)
            self.assertEqual(json.loads(merged)["cells"], [code("demo", ["print(8)"], "7\n")])
            self.out = self.tmp / str(i)
            self.assertEqual(json.loads(self.render())["cells"], [code("demo", "print(8)")])

    def test_independent_edits_and_downstream_outputs(self):
        stale = code("result", "x+y", "3")
        stale["metadata"] = {"execution": {"t": "test"}, "tags": ["chart"]}
        versions = [book(code("a", a), code("b", b), stale, metadata={"widgets": {}, "other": 1})
                    for a, b in [("x=1", "y=2"), ("x=2", "y=2"), ("x=1", "y=4")]]
        self.snapshots(*versions)
        merged = json.loads(self.render())
        self.assertEqual(merged["metadata"], {"other": 1})
        self.assertEqual([c["source"] for c in merged["cells"]], ["x=2", "y=4", "x+y"])
        self.assertEqual(merged["cells"][2]["metadata"], {"tags": ["chart"]})
        self.assertEqual(merged["cells"][2]["outputs"], [])

    def test_explicit_cell_choice_and_private_preview(self):
        self.snapshots(*(book(code("C_1", v)) for v in ["x", "my_private_value", "new"]))
        plan = self.cli()
        self.assertEqual(plan["needed"], ["cell.C_1"])
        self.assertNotIn("my_private_value", json.dumps(plan))
        self.assertIn("my_private_value", json.dumps(self.cli("plan", "--preview")))
        self.cli("render", "--review", plan["review"], "--out", self.out, fails=True)
        self.assertFalse(self.out.exists())
        self.assertEqual(json.loads(self.render("--pick", "cell.C_1=theirs"))["cells"],
                         [code("C_1", "new")])

    def test_delete_edit(self):
        self.snapshots(book(code("c", "base")), book(), book(code("c", "update")))
        self.assertEqual(self.cli()["needed"], ["cell.c"])
        self.assertEqual(json.loads(self.render("--pick", "cell.c=ours"))["cells"], [])

    def test_metadata_false_is_not_zero(self):
        self.snapshots(*(book(metadata={"value": v}) for v in [0, False, 2]))
        self.assertEqual(self.cli()["needed"], ["metadata"])
        self.assertIs(json.loads(self.render("--pick", "metadata=ours"))["metadata"]["value"], False)

    def by_order(self, *orders):
        self.snapshots(*(book(*(code(k, k) for k in seq)) for seq in orders))

    def test_moved_cell_and_concurrent_edit(self):
        a, b = code("a", "v"), code("b", "b")
        self.snapshots(book(a, b), book(b, a), book(code("a", "update"), b))
        self.assertEqual(json.loads(self.render())["cells"], [b, code("a", "update")])

    def test_distinct_insertion_points(self):
        self.by_order("abc", "axbc", "abyc")
        self.assertEqual(self.cli()["cell_order"], list("axbyc"))

    def test_same_gap_requires_exact_order(self):
        self.by_order("ab", "axb", "ayb")
        self.assertEqual(self.cli()["needed"], ["--order"])
        for order in ["a,x,b", "a,x,x,b", "a,x,y,b,c"]:
            self.cli("plan", "--order", order, fails=True)
        result = json.loads(self.render("--order", "a,y,x,b"))
        self.assertEqual([c["id"] for c in result["cells"]], list("ayxb"))

    def test_cycle_requires_review(self):
        self.by_order("abc", "bac", "acb")
        self.assertEqual(self.cli()["needed"], ["--order"])

    def test_attachments_survive(self):
        c = {"cell_type": "markdown", "id": "c", "source": "![a](attachment:a)",
             "metadata": {}, "attachments": {"a": {"image/png": "YQ=="}}}
        self.snapshots(book(), book(c), book())
        self.assertEqual(json.loads(self.render())["cells"], [c])

    def test_reject_malformed_inputs(self):
        a = code("a", "x")
        for invalid in [book(a, a), book(code("a.b", "bad")), book(code("a", [1])),
                        b'{"cells":[],"cells":[]}', book(metadata={"x": float("nan")}),
                        b"\xff", b"{", book(a).replace(b'"nbformat_minor": 5', b'"nbformat_minor": 4')]:
            self.snapshots(book(), invalid, book())
            self.cli(fails=True)
        self.assertFalse(self.out.exists())

    def test_stale_review_and_no_overwrite(self):
        files = self.snapshots(book(), book(), book())
        token = self.cli()["review"]
        files[1].write_bytes(book(code("a", "changed")))
        self.cli("render", "--review", token, "--out", self.out, fails=True)
        self.assertFalse(self.out.exists())
        self.out.write_bytes(b"keep")
        self.cli("render", "--review", self.cli()["review"], "--out", self.out, fails=True)
        self.assertEqual(self.out.read_bytes(), b"keep")

    def test_no_unrequested_or_duplicate_picks(self):
        self.snapshots(*(book(code("a", v)) for v in ("old", "new", "other")))
        for picks in [("--pick", "cell.b=ours"), ("--pick", "cell.a=base"),
                      ("--pick", "cell.a=ours", "--pick", "cell.a=theirs")]:
            self.cli("plan", *picks, fails=True)

class IndexTests(CLI):
    def git(self, *args, conflict=False):
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
        env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        result = subprocess.run(["git", "--literal-pathspecs", "-c", "user.name=Example",
                                 "-c", "user.email=example@example.invalid",
                                 "-c", "core.autocrlf=false", *args],
                                cwd=self.root, env=env, capture_output=True)
        self.assertEqual(result.returncode, int(conflict), result.stderr)
        return result.stdout

    def conflict(self, name, base, ours, theirs):
        self.root = self.tmp / "repository"
        self.root.mkdir()
        self.git("init", "-b", "local")
        self.path = self.root / name

        def commit(label, data):
            if data is not None:
                self.path.write_bytes(data)
                self.git("add", "--", name)
            elif self.path.exists():
                self.path.unlink()
                self.git("add", "-u", "--", name)
            self.git("commit", "-m", label, "--allow-empty")

        commit("base", base)
        self.git("branch", "other")
        commit("local", ours)
        self.git("switch", "other")
        commit("other", theirs)
        self.git("switch", "local")
        self.git("merge", "--no-edit", "other", conflict=True)
        self.options = ["--repo", self.root, "--path", name]
        self.index = self.root / ".git" / "index"
        self.before = self.index.read_bytes(), self.path.read_bytes()

    def assert_untouched(self):
        self.assertEqual(self.before, (self.index.read_bytes(), self.path.read_bytes()))

    def test_git_index_notebook_and_literal_path(self):
        self.conflict("test [1] 空.ipynb",
                      *(book(code("a", a), code("b", b)) for a, b in
                        [("1", "2"), ("3", "2"), ("1", "4")]))
        self.assertEqual(json.loads(self.render())["cells"], [code("a", "3"), code("b", "4")])
        self.assert_untouched()

    def test_modify_delete_both_outcomes(self):
        self.conflict("file", b"base", b"changed\r\n", None)
        plan = self.cli()
        self.assertIsNone(plan["stages"]["theirs"])
        result = self.cli("render", "--review", plan["review"], "--pick", "file=theirs")
        self.assertEqual(result["result"], "recommend deletion only")
        self.assertEqual(self.render("--pick", "file=ours"), b"changed\r\n")
        self.assert_untouched()

    def test_add_add_binary(self):
        self.conflict("data", None, b"ours\0", b"theirs\0\xff")
        self.assertEqual(self.cli()["needed"], ["file"])
        self.assertEqual(self.render("--pick", "file=theirs"), b"theirs\0\xff")
        self.assert_untouched()

    def test_add_add_notebook_clears_results(self):
        self.conflict("test.ipynb", None, book(), book(code("a", "1", "1")))
        self.assertEqual(json.loads(self.render("--pick", "file=theirs"))["cells"], [code("a", "1")])
        self.assert_untouched()

    def test_text_content_and_output_guard(self):
        self.conflict("words", b"empty", b"ours", b"theirs")
        plan = self.cli()
        self.assertEqual(plan["needed"], ["content"])
        self.cli("render", "--review", plan["review"], "--pick", "content=ours",
                 "--out", self.root / "newfile", fails=True)
        self.assertFalse((self.root / "newfile").exists())
        self.assertEqual(self.render("--pick", "content=ours"), b"ours")
        self.assert_untouched()

    def test_staged_resolution_invalidates_plan(self):
        self.conflict("x", None, b"old", b"new")
        token = self.cli()["review"]
        self.git("add", "--", "x")
        self.cli("render", "--review", token, "--pick", "file=ours", "--out", self.out, fails=True)
        self.assertFalse(self.out.exists())

    def test_two_hunks_keep_clean_edits_and_opposite_picks(self):
        def lines(a, b, c, d):
            return ("\n".join([a, "1", "2", "3", "4", b, "5", "6", "7", "8", c,
                               "9", "10", "11", d]) + "\n").encode()
        self.conflict("message.txt", lines("A", "B", "C", "D"),
                      lines("L", "mine1", "mine2", "D"), lines("A", "their1", "their2", "R"))
        report = self.cli("plan", "--hunks")
        self.assertEqual(report["needed"], ["hunk.1", "hunk.2"])
        self.assertNotIn("mine1", json.dumps(report))
        self.assertIn("mine1", json.dumps(self.cli("plan", "--hunks", "--preview")))
        self.cli("render", "--review", report["review"], "--pick", "content=ours",
                 "--out", self.out, fails=True)
        data = self.render("--hunks", "--pick", "hunk.1=ours", "--pick", "hunk.2=theirs")
        self.assertEqual(data, lines("L", "mine1", "their2", "R"))
        self.assert_untouched()

    def test_crlf_hunk(self):
        self.conflict("example.txt", b"a\r\nb\r\n", b"x\r\nb\r\n", b"y\r\nb\r\n")
        self.assertEqual(self.render("--hunks", "--pick", "hunk.1=ours"), b"x\r\nb\r\n")
        self.assert_untouched()

    def test_deletion_hunk(self):
        self.conflict("example.txt", b"start\nold\nend\n", b"start\nend\n", b"start\nnew\nend\n")
        self.assertEqual(self.render("--hunks", "--pick", "hunk.1=ours"), b"start\nend\n")
        self.assert_untouched()

    def test_existing_markers_block_hunk_mode(self):
        self.conflict("example.txt", b"base\n", b"=======\n", b"other\n")
        self.cli("plan", "--hunks", fails=True)
        self.assertEqual(self.render("--pick", "content=ours"), b"=======\n")
        self.assert_untouched()

    def test_no_final_newline_blocks_hunk_mode(self):
        self.conflict("example.txt", b"base\n", b"mine", b"other\n")
        self.cli("plan", "--hunks", fails=True)
        self.assertEqual(self.render("--pick", "content=ours"), b"mine")
        self.assert_untouched()

    def test_bad_paths(self):
        self.conflict("x", b"old", b"mine", b"theirs")
        for name in ["../x", "/x", "x/", ".", "missing", "C:/x", "*"]:
            self.options[-1] = name
            self.cli(fails=True)
        self.assert_untouched()


if __name__ == "__main__":
    unittest.main()
