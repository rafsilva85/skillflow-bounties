"""Regression checks with no project credentials or external package downloads."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import update


class UpdateTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.cache = self.base / "cache"
        self.root = self.make_project("web app")
        fake = patch.object(update, "run_npm", side_effect=self.fake_npm)
        self.npm = fake.start()
        self.addCleanup(fake.stop)

    def make_project(self, folder, section="dependencies", spec="^1.2.2", name="demo"):
        root = self.base / folder
        root.mkdir()
        manifest = {"name": "app", section: {name: spec}, "private": True}
        lock = {"lockfileVersion": 3, "packages": {
            "": {section: {name: spec}}, "node_modules/" + name: {"version": "1.2.2"}}}
        for file, obj in zip(update.FILES, [manifest, lock]):
            (root / file).write_bytes((json.dumps(obj, indent=4) + "\n").replace("\n", "\r\n").encode())
        return root

    def fake_npm(self, work, args, cache, online):
        # Replace the resolver only. The command still validates, stages and
        # publishes the pair, just as it does with the real npm executable.
        self.assertNotEqual(work, self.root)
        if args[0] == "ci":
            self.assertIn("--dry-run", args)
            return
        name, _, version = args[1].rpartition("@")
        manifest, lock = map(update.decode, update.read_pair(work))
        section = "devDependencies" if "--save-dev" in args else "dependencies"
        spec = version if "--save-exact" in args else args[-1].split("=")[1] + version
        manifest[section][name] = spec
        lock["packages"][""][section][name] = spec
        lock["packages"]["node_modules/" + name]["version"] = version
        for file, obj in zip(update.FILES, [manifest, lock]):
            (work / file).write_text(json.dumps(obj), encoding="utf-8")

    def invoke(self, *projects, args=(), target="demo@1.2.3", code=0):
        out = StringIO()
        with redirect_stdout(out):
            actual = update.main([target, *map(str, projects), "--cache", str(self.cache), *args])
        self.assertEqual(actual, code, out.getvalue())
        return json.loads(out.getvalue())["projects"]

    def test_preview_then_only_apply_selected_project_and_repeat(self):
        second = self.make_project("api", "devDependencies", "~1.2.2")
        original = update.read_pair(self.root)
        other = update.read_pair(second)
        web, api = self.invoke(self.root, second, second)
        self.assertEqual([web["status"], api["status"]], ["planned"] * 2)
        self.assertEqual(update.read_pair(self.root), original)
        self.assertEqual(update.read_pair(second), other)
        changed = self.invoke(self.root, second, args=["--apply", api["review_id"]])
        self.assertEqual([r["status"] for r in changed], ["planned", "applied"])
        self.assertEqual(update.read_pair(self.root), original)
        self.assertEqual(update.read_pair(second)[0], other[0].replace(b"~1.2.2", b"~1.2.3"))
        updated = update.read_pair(second)
        self.assertEqual(self.invoke(second)[0]["status"], "unchanged")
        self.assertEqual(update.read_pair(second), updated)

    def test_same_bytes_in_other_folder_do_not_authorize_an_update(self):
        other = self.make_project("twin")
        original = update.read_pair(other)
        review = self.invoke(self.root)[0]["review_id"]
        plan = self.invoke(other, args=["--apply", review], code=1)
        self.assertEqual(plan[0]["status"], "planned")
        self.assertEqual(update.read_pair(other), original)

    def test_stale_plan_leaves_user_edit_intact(self):
        review = self.invoke(self.root)[0]["review_id"]
        path = self.root / "package.json"
        path.write_bytes(path.read_bytes() + b"\n")
        current = update.read_pair(self.root)
        proposal = self.invoke(self.root, args=["--apply", review], code=1)
        self.assertNotEqual(proposal[0]["review_id"], review)
        self.assertEqual(update.read_pair(self.root), current)

    def test_new_shrinkwrap_during_resolution_blocks_both_writes(self):
        before = update.read_pair(self.root)
        receipt = self.invoke(self.root)[0]["review_id"]
        shrinkwrap = self.root / "npm-shrinkwrap.json"

        def finish(work, args, cache, online):
            self.fake_npm(work, args, cache, online)
            if args[0] == "ci":
                shrinkwrap.write_bytes(before[1])

        self.npm.side_effect = finish
        with patch.object(update, "replace_file") as replace:
            row, = self.invoke(self.root, args=["--apply", receipt], code=1)
        replace.assert_not_called()
        self.assertEqual(row["status"], "blocked")
        self.assertEqual(update.read_pair(self.root), before)
        self.assertEqual(shrinkwrap.read_bytes(), before[1])

    def test_new_npmrc_between_writes_restores_manifest(self):
        before = update.read_pair(self.root)
        config = self.root / ".npmrc"
        replace = update.replace_file

        def publish(path, data):
            replace(path, data)
            if path.name == "package.json" and data != before[0]:
                config.write_text("save-exact=true\n")

        writer = patch.object(update, "replace_file", side_effect=publish)
        with writer, self.assertRaisesRegex(ValueError, "manual review"):
            update.apply_pair(self.root, before, (b"new", b"lock"))
        self.assertEqual(update.read_pair(self.root), before)
        self.assertEqual(config.read_text(), "save-exact=true\n")

    def test_rollback_keeps_a_replacement_symlink_with_matching_bytes(self):
        before = update.read_pair(self.root)
        manifest = self.root / "package.json"
        moved = self.base / "moved.json"
        replace = update.replace_file

        def publish(path, data):
            replace(path, data)
            if path == manifest and data != before[0]:
                manifest.rename(moved)
                manifest.symlink_to(moved)

        writer = patch.object(update, "replace_file", side_effect=publish)
        with writer, self.assertRaises(ValueError):
            update.apply_pair(self.root, before, (b"new", b"lock"))
        self.assertTrue(manifest.is_symlink())
        self.assertEqual(moved.read_bytes(), b"new")
        self.assertEqual((self.root / "package-lock.json").read_bytes(), before[1])

    def test_failed_second_replace_restores_first(self):
        original = update.read_pair(self.root)
        receipt = self.invoke(self.root)[0]["review_id"]
        replace = os.replace

        def fail_second(old, new):
            if new == self.root / "package-lock.json":
                raise PermissionError("fixture lock is read-only")
            replace(old, new)

        with patch.object(os, "replace", side_effect=fail_second):
            failure = self.invoke(self.root, args=["--apply", receipt], code=1)
        self.assertEqual(failure[0]["status"], "blocked")
        self.assertEqual(update.read_pair(self.root), original)
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), sorted(update.FILES))

    def test_failure_in_one_repository_cannot_stop_a_reviewed_peer(self):
        other = self.make_project("api")
        old = update.read_pair(self.root)
        receipt = self.invoke(other)[0]["review_id"]
        (self.root / ".npmrc").write_text("registry=https://example.invalid/")
        results = self.invoke(self.root, other, args=["--apply", receipt], code=1)
        self.assertEqual([r["status"] for r in results], ["blocked", "applied"])
        self.assertEqual(update.read_pair(self.root), old)

    def test_scoped_package_preserves_exact_pin(self):
        root = self.make_project("scoped", spec="1.2.2", name="@scope/demo")
        target = "@scope/demo@1.3.0"
        receipt = self.invoke(root, target=target)[0]["review_id"]
        self.invoke(root, args=["--apply", receipt], target=target)
        self.assertEqual(update.decode(update.read_pair(root)[0])["dependencies"],
                         {"@scope/demo": "1.3.0"})

    def test_unsupported_specs_and_untracked_packages(self):
        for i, spec in enumerate(["file:../x", "git+ssh://example.invalid/x", "workspace:*", "*"]):
            with self.subTest(spec=spec):
                root = self.make_project(str(i), spec=spec)
                self.assertEqual(self.invoke(root, code=1)[0]["status"], "blocked")
        self.assertEqual(self.invoke(self.root, target="unused@1.2.3")[0]["status"], "skipped")
        self.npm.assert_not_called()

    def test_locked_version_must_satisfy_manifest_even_on_noop(self):
        for i, spec in enumerate(["1.2.1", "^0.2.2", "~1.1.0", "^1.2.4"]):
            with self.subTest(spec=spec):
                root = self.make_project(str(i), spec=spec)
                before = update.read_pair(root)
                for target in ["demo@1.2.2", "demo@1.2.3"]:
                    row = self.invoke(root, target=target, code=1)[0]
                    self.assertEqual(row["status"], "blocked")
                    self.assertIn("locked version", row["reason"])
                    self.assertEqual(update.read_pair(root), before)
        self.npm.assert_not_called()

    def test_stable_range_bounds(self):
        for spec, version, valid in [
            ("1.2.3", "1.2.3", True), ("1.2.3", "1.2.4", False),
            ("^1.2.3", "1.9.9", True), ("^1.2.3", "1.1.9", False),
            ("~1.2.3", "1.2.8", True), ("~1.2.3", "1.3.0", False),
            ("^0.2.3", "0.2.9", True), ("^0.2.3", "0.3.0", False),
            ("^0.0.3", "0.0.4", False), ("~0.0.3", "0.0.4", True),
            ("^0.0.0", "0.0.0", True), ("^0.0.0", "0.0.1", False),
        ]:
            with self.subTest(spec=spec, version=version):
                self.assertEqual(update.satisfies(update.SPEC.fullmatch(spec), version), valid)

    def test_version_limits(self):
        for target in ["demo@1.1.0", "demo@2.0.0"]:
            self.assertEqual(self.invoke(self.root, target=target, code=1)[0]["status"], "blocked")
        self.npm.assert_not_called()
        allowed = self.invoke(self.root, target="demo@2.0.0", args=["--allow-major"])
        self.assertEqual(allowed[0]["status"], "planned")

    def test_symlinks_and_duplicate_keys_are_rejected(self):
        twin = self.make_project("twin")
        path = self.root / "package.json"
        path.write_text('{"private": true, "private": false}')
        self.assertEqual(self.invoke(self.root, code=1)[0]["status"], "blocked")
        path.unlink()
        path.symlink_to(twin / "package.json")
        self.assertEqual(self.invoke(self.root, code=1)[0]["status"], "blocked")
        self.npm.assert_not_called()

    def test_invalid_json_in_one_project_does_not_hide_other_results(self):
        broken = self.make_project("bad")
        (broken / "package-lock.json").write_text("[")
        rows = self.invoke(broken, self.root, code=1)
        self.assertEqual([r["status"] for r in rows], ["blocked", "planned"])

    def test_concurrent_edit_before_publish_is_preserved(self):
        original = update.read_pair(self.root)
        edited = (original[0] + b" ", original[1])
        (self.root / update.FILES[0]).write_bytes(edited[0])
        with self.assertRaisesRegex(ValueError, "changed"):
            update.apply_pair(self.root, original, (b"new", b"lock"))
        self.assertEqual(update.read_pair(self.root), edited)

    def test_unresolvable_path_does_not_stop_other_projects(self):
        loop = self.base / "loop"
        loop.symlink_to(loop)
        rows = self.invoke(loop, self.root, code=1)
        self.assertEqual([r["status"] for r in rows], ["blocked", "planned"])
        self.assertEqual(rows[1]["from_spec"], "^1.2.2")
        self.assertEqual(rows[1]["to_spec"], "^1.2.3")

    def test_unsupported_project_features_are_not_resolved(self):
        for i, field in enumerate(["workspaces", "overrides", "packageManager"]):
            root = self.make_project(str(i))
            manifest = update.decode(update.read_pair(root)[0])
            manifest[field] = {"workspaces": ["apps/*"], "overrides": {"demo": "1.2.3"},
                               "packageManager": "pnpm@9.0.0"}[field]
            (root / "package.json").write_text(json.dumps(manifest))
            self.assertEqual(self.invoke(root, code=1)[0]["status"], "blocked")
        (self.root / ".npmrc").symlink_to(self.base / "missing")
        self.assertEqual(self.invoke(self.root, code=1)[0]["status"], "blocked")
        self.npm.assert_not_called()

    def test_timeout_is_per_project(self):
        def slow_first(*args):
            self.npm.side_effect = self.fake_npm
            raise subprocess.TimeoutExpired("npm", 120)
        self.npm.side_effect = slow_first
        other = self.make_project("later")
        rows = self.invoke(self.root, other, code=1)
        self.assertEqual([r["status"] for r in rows], ["blocked", "planned"])


if __name__ == "__main__":
    unittest.main()
