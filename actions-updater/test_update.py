"""Black-box tests against disposable, local Git repositories."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).with_name("update.py").resolve()
ACTION = "actions/checkout"
OLD = "v4"
NEW = "ab" * 20
CI = Path(".github/workflows/ci.yml")
HEADER = "on: push\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n"
STEP = "      - uses: actions/checkout@v4\n"


def git(repo, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return subprocess.check_output(["git", "-C", repo, *args], env=env, text=True).strip()


class UpdateTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()

    def repo(self, name, workflow=HEADER + STEP, extra=None):
        repo = self.root / name
        (repo / CI).parent.mkdir(parents=True)
        git(repo, "init", "-q")
        git(repo, "config", "core.autocrlf", "false")
        (repo / CI).write_bytes(workflow.encode())
        if extra:
            (repo / CI).with_name("other.yaml").write_bytes(extra.encode())
        git(repo, "add", ".github")
        git(repo, "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
            "-c", "commit.gpgsign=false", "commit", "-qm", "initial")
        return repo

    def cli(self, *repos, action=ACTION, old=OLD, new=NEW, approve=None, fail=False):
        args = [sys.executable, SCRIPT, action, old, new, *repos]
        if approve is not None:
            args.extend(["--approve", approve])
        result = subprocess.run(args, cwd=self.root, capture_output=True, text=True)
        if fail:
            self.assertNotEqual(result.returncode, 0, result.stdout)
            return
        self.assertEqual(result.returncode, 0, result.stderr or result.stdout)
        rows = json.loads(result.stdout)
        self.assertIsInstance(rows, list)
        self.assertEqual(len(rows), len(repos))
        return rows

    def approval(self, repo, **kwargs):
        row, = self.cli(repo, **kwargs)
        self.assertEqual(row["status"], "ready", row)
        self.assertIsInstance(row["approval"], str)
        self.assertTrue(row["approval"])
        return row["approval"]

    def test_batch_preview_is_read_only_and_approval_is_per_repo(self):
        a, b = self.repo("a"), self.repo("b")
        current = self.repo("current", HEADER + STEP.replace(OLD, NEW))
        absent = self.repo("absent", HEADER + STEP.replace(ACTION, "actions/cache"))
        mixed = self.repo("mixed", extra=HEADER + STEP.replace(OLD, "v3"))
        repos = [a, b, current, absent, mixed]
        rows = self.cli(*repos)
        self.assertEqual({Path(r["repo"]).name: r["status"] for r in rows}, {
            "a": "ready", "b": "ready", "current": "current",
            "absent": "absent", "mixed": "blocked",
        })
        token = self.approval(a)
        self.cli(a, b, approve=token, fail=True)
        self.cli(b, approve=token, fail=True)
        self.cli(a, new="cd" * 20, approve=token, fail=True)
        for repo in repos:
            self.assertEqual(git(repo, "status", "--porcelain"), "")

    def test_apply_preserves_bytes_and_index_then_previews_as_current(self):
        workflow = (HEADER + "      - uses: 'actions/checkout@v4'  # keep\n"
                    '      - uses: "actions/checkout@v4"\n'
                    "      - run: |\n          echo 'uses: actions/checkout@v4'")
        workflow = workflow.replace("\n", "\r\n")
        repo = self.repo("with spaces", workflow)
        head = git(repo, "rev-parse", "HEAD")
        token = self.approval(repo)
        row, = self.cli(repo, approve=token)
        self.assertEqual(row["status"], "applied")
        expected = workflow.replace("@v4", "@" + NEW, 2).encode()
        self.assertEqual((repo / CI).read_bytes(), expected)
        self.assertEqual(git(repo, "rev-parse", "HEAD"), head)
        self.assertEqual(git(repo, "diff", "--cached", "--name-only"), "")
        self.assertEqual(git(repo, "diff", "--name-only"), CI.as_posix())
        self.assertEqual(self.cli(repo)[0]["status"], "current")
        self.cli(repo, approve=token, fail=True)
        self.assertEqual((repo / CI).read_bytes(), expected)

    def test_changed_unrelated_workflow_invalidates_approval(self):
        other = HEADER + STEP.replace(ACTION, "actions/cache")
        repo = self.repo("stale", extra=other)
        token = self.approval(repo)
        path = (repo / CI).with_name("other.yaml")
        changed = (other + "# edited after preview\n").encode()
        path.write_bytes(changed)
        self.cli(repo, approve=token, fail=True)
        self.assertEqual(path.read_bytes(), changed)
        self.assertEqual((repo / CI).read_bytes(), (HEADER + STEP).encode())

    def test_reusable_workflow_pinned_to_full_sha(self):
        target = "acme/build/.github/workflows/release.yml"
        old = "1" * 40
        workflow = f"on: push\njobs:\n  release:\n    uses: {target}@{old}\n"
        repo = self.repo("reusable", workflow)
        token = self.approval(repo, action=target, old=old)
        self.cli(repo, action=target, old=old, approve=token)
        self.assertEqual((repo / CI).read_text(), workflow.replace(old, NEW))

    def test_exact_action_path_and_scope(self):
        workflow = (HEADER + "      - uses: Acme/Tools/build@v4\n"
                    "      - uses: acme/tools/build-extra@v4\n"
                    "      - uses: ./local/action\n"
                    "      - uses: docker://alpine:3\n")
        repo = self.repo("path", workflow)
        target = "acme/tools/build"
        token = self.approval(repo, action=target)
        self.cli(repo, action=target, approve=token)
        self.assertEqual((repo / CI).read_text(), workflow.replace(OLD, NEW, 1))

    def test_two_files_in_one_patch_and_no_trailing_newline(self):
        second = HEADER + STEP.replace("uses:", "USES:").rstrip()
        repo = self.repo("both", extra=second)
        self.cli(repo, approve=self.approval(repo))
        for name, workflow in [("ci.yml", HEADER + STEP), ("other.yaml", second)]:
            self.assertEqual((repo / CI).with_name(name).read_bytes(),
                             workflow.replace("@v4", "@" + NEW).encode())
        self.assertEqual(self.cli(repo)[0]["status"], "current")

    def test_new_commit_invalidates_approval_even_with_identical_files(self):
        repo = self.repo("new-head")
        token = self.approval(repo)
        git(repo, "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
            "-c", "commit.gpgsign=false", "commit", "--allow-empty", "-qm", "next")
        self.cli(repo, approve=token, fail=True)
        self.assertEqual(git(repo, "status", "--porcelain"), "")
        self.assertNotEqual(self.approval(repo), token)

    def test_untracked_and_symlinked_workflows(self):
        repo = self.repo("extra")
        link = (repo / CI).with_name("extra.yaml")
        link.write_text(HEADER + STEP)
        self.assertEqual(self.cli(repo)[0]["status"], "blocked")
        link.unlink()
        link.symlink_to("ci.yml")
        self.assertEqual(self.cli(repo)[0]["status"], "blocked")
        self.assertEqual((repo / CI).read_text(), HEADER + STEP)

    def test_invalid_inputs_do_not_mutate_the_workflow(self):
        repo = self.repo("bad-input")
        for new in ("v5", NEW[:7], OLD):
            self.cli(repo, new=new, fail=True)
        self.assertEqual(git(repo, "status", "--porcelain"), "")

    def test_ambiguous_yaml_is_blocked(self):
        cases = {
            "duplicate": STEP + "        uses: actions/checkout@v4\n",
            "alias": "      - &step\n        uses: actions/checkout@v4\n      - *step\n",
        }
        for name, steps in cases.items():
            with self.subTest(name=name):
                repo = self.repo(name, HEADER + steps)
                self.assertEqual(self.cli(repo)[0]["status"], "blocked")
                self.assertEqual(git(repo, "status", "--porcelain"), "")


if __name__ == "__main__":
    unittest.main()
