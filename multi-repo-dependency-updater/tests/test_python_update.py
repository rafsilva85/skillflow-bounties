"""Python pin behavior and full resolution against disposable local wheels."""

import importlib.util
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

if sys.version_info < (3, 11) or not importlib.util.find_spec("packaging"):
    raise unittest.SkipTest("Python mode needs Python 3.11+ and packaging")

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import python_update as updater
from python_demo import fixtures, run, wheel


class PythonUpdates(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.wheels, self.roots = fixtures(self.base)
        self.first, self.second, self.third = self.roots
        self.pin = self.first / updater.PIN

    def test_compare_replay_and_selective_apply(self):
        files = [p / updater.PIN for p in self.roots]
        old = [p.read_bytes() for p in files]
        common = ("--candidate", "1.9.1")
        plan = run(self.wheels, self.roots, *common, "--candidate", "1.10.0")
        self.assertEqual(plan["highest_common"], "1.9.1")
        a, b, c = [p["options"] for p in plan["projects"]]
        self.assertEqual(a["1.10.0"]["status"], "planned")
        self.assertIn("legacy-bridge", b["1.10.0"]["reason"])
        self.assertIn("pyproject.toml", c["1.10.0"]["reason"])
        pick = a["1.9.1"]
        self.assertIn({"name": "leaf", "from": "3.0", "to": "3.1"}, pick["resolved_changes"])
        self.assertEqual([p.read_bytes() for p in files], old)
        result = run(self.wheels, self.roots, *common, "--apply", pick["review_id"])
        self.assertEqual(result["projects"][0]["options"]["1.9.1"]["status"], "applied")
        self.assertEqual(
            [p.read_bytes() for p in files], [old[0].replace(b"1.8.0", b"1.9.1"), *old[1:]]
        )
        rerun = run(self.wheels, [self.first], *common)
        self.assertEqual(rerun["projects"][0]["options"]["1.9.1"], {"status": "unchanged"})

    def test_versions_sort_numerically_and_paths_are_unique(self):
        roots = [self.first, self.first / ".", self.first]
        result = run(self.wheels, roots, "--candidate", "1.10.0", "--candidate", "1.9.1")
        self.assertEqual(len(result["projects"]), 1)
        self.assertEqual(result["highest_common"], "1.10.0")

    def test_one_stale_selection_invalidates_the_whole_batch(self):
        pair = [self.first, self.third]
        args = ("--candidate", "1.9.1")
        plan = run(self.wheels, pair, *args)
        ids = [p["options"]["1.9.1"]["review_id"] for p in plan["projects"]]
        old = [updater.snapshot(root) for root in pair]
        (self.third / "requirements.in").write_bytes(b"# new policy\n")
        after = run(self.wheels, pair, *args, "--apply", ids[0], "--apply", ids[1], code=1)
        self.assertIn("No writes", after["apply_error"])
        self.assertEqual(updater.snapshot(self.first), old[0])
        self.assertEqual((self.third / updater.PIN).read_bytes(), old[1][updater.PIN])

    def test_same_release_new_wheel_invalidates_approval(self):
        args = ("--candidate", "1.9.1")
        before = self.pin.read_bytes()
        row = run(self.wheels, [self.first], *args)["projects"][0]
        wheel(self.wheels, "leaf", "3.1", extra="Summary: changed\n")
        result = run(
            self.wheels,
            [self.first],
            *args,
            "--apply",
            row["options"]["1.9.1"]["review_id"],
            code=1,
        )
        self.assertIn("apply_error", result)
        self.assertEqual(self.pin.read_bytes(), before)

    def test_missing_wheel_and_failing_baseline_are_not_compatible(self):
        self.pin.write_text("trail-map==1.8.0\nmissing-package==4.2\n")
        result = run(self.wheels, [self.first, self.third], "--candidate", "1.9.1", code=1)
        self.assertIsNone(result["highest_common"])
        self.assertEqual(result["projects"][0]["status"], "blocked")
        self.assertEqual(result["projects"][1]["options"]["1.9.1"]["status"], "planned")

    def test_no_matching_project_has_no_common_release(self):
        self.pin.write_text("other==1.1\n")
        row = run(self.wheels, [self.first], "--candidate", "1.9.1", code=1)
        self.assertIsNone(row["highest_common"])
        self.assertEqual(row["projects"][0]["status"], "skipped")

    def test_name_normalization_and_active_pin_only(self):
        text = (
            '# café 1.8.0\r\nTrail.Map==5.0 ; python_version < "3.0"\r\n'
            ' Trail__Map[opt] == 1.8.0 ; python_version >= "3.11"  # stay'
        )
        self.pin.write_bytes(text.encode())
        project = updater.inspect(self.first, "trail-map")
        self.assertEqual(project.changed("1.9.1"), text.replace("== 1.8.0", "== 1.9.1").encode())

    def test_active_source_marker_is_a_hard_limit(self):
        source = (
            'trail-map!=1.9.1 ; python_version >= "3.11"\ntrail-map<1.8 ; python_version < "3"\n'
        )
        (self.first / "requirements.in").write_text(source)
        p = updater.inspect(self.first, "trail-map")
        self.assertEqual(len(p.constraints), 1)
        with self.assertRaisesRegex(ValueError, "requirements.in:1"):
            updater.resolve(p, "trail-map", "1.9.1", self.wheels)

    def test_invalid_inputs_do_not_reach_the_resolver(self):
        for value in [
            "-r other.txt",
            "--index-url https://example.invalid",
            "demo @ https://example.invalid/demo.whl",
            "trail_map>=1.2",
            "trail-map==1.8\nTRAIL.MAP==1.8",
            "trail-map==1.8 --hash=sha256:0000",
            "trail-map==1.8.*",
            "trail-map==2.0rc1",
        ]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.pin.write_text(value)
                updater.inspect(self.first, "trail-map")

    def test_incompatible_interpreter_and_dynamic_metadata(self):
        for item in [
            'requires-python = ">=88"',
            'dynamic = ["dependencies"]',
            "dependencies = [123]",
            'dependencies = ["demo @ file:///tmp/demo"]',
        ]:
            with self.subTest(item=item), self.assertRaises(ValueError):
                (self.first / "pyproject.toml").write_text("[project]\n" + item)
                updater.inspect(self.first, "trail-map")

    def test_native_lock_and_symlinks_fail_closed(self):
        lock = self.first / "uv.lock"
        lock.touch()
        with self.assertRaisesRegex(ValueError, "uv.lock"):
            updater.snapshot(self.first)
        lock.unlink()
        self.pin.unlink()
        self.pin.symlink_to(self.third / updater.PIN)
        with self.assertRaisesRegex(ValueError, "regular"):
            updater.snapshot(self.first)

    def test_direct_references_in_wheel_metadata_are_blocked(self):
        wheel(self.wheels, "remote", "1.0", "other @ https://example.invalid/file.whl")
        with self.assertRaisesRegex(ValueError, "Direct references"):
            updater.stage_wheels(self.wheels, self.base / "staged")

    def test_major_requires_consent_and_downgrade_blocks(self):
        p = updater.inspect(self.first, "trail-map")
        for item in ["1.7.0", "2.0.0"]:
            with self.subTest(item=item), self.assertRaises(ValueError):
                updater.review(p, "trail-map", item, {}, self.wheels, False)
        with patch.object(updater, "resolve", return_value={}):
            row = updater.review(p, "trail-map", "2.0.0", {}, self.wheels, True)
        self.assertEqual(row["status"], "planned")

    def test_rollback_after_second_replace_preserves_modes(self):
        self.pin.chmod(0o640)
        projects = [updater.inspect(root, "trail-map") for root in self.roots]
        replace = os.replace

        def fail_second(src, dest):
            if dest.parent == self.second:
                raise PermissionError("test")
            replace(src, dest)

        with (
            patch.object(os, "replace", side_effect=fail_second),
            self.assertRaises(PermissionError),
        ):
            updater.publish([(p, "1.9.1", {}) for p in projects])
        self.assertEqual(self.pin.stat().st_mode & 0o777, 0o640)
        for p in projects:
            self.assertEqual(updater.snapshot(p.root), p.files)

    def test_rollback_keeps_an_intervening_user_edit(self):
        a, b = [updater.inspect(root, "trail-map") for root in self.roots[:2]]
        original = updater.replace_file

        def edit_then_fail(path, content):
            if path.parent == self.second:
                self.pin.write_bytes(b"# intervening change")
                raise PermissionError("test")
            original(path, content)

        with (
            patch.object(updater, "replace_file", side_effect=edit_then_fail),
            self.assertRaisesRegex(ValueError, "Manual recovery"),
        ):
            updater.publish([(a, "1.9.1", {}), (b, "1.9.1", {})])
        self.assertEqual(self.pin.read_bytes(), b"# intervening change")

    def test_identical_inputs_share_resolution_but_not_approvals(self):
        from argparse import Namespace

        twin = self.base / "same contents"
        twin.mkdir()
        (twin / updater.PIN).write_bytes(self.pin.read_bytes())
        args = Namespace(
            name="trail-map",
            candidate=["1.9.1"],
            projects=[self.first, twin],
            allow_major=False,
            apply=[],
        )
        with patch.object(updater, "pip_graph", wraps=updater.pip_graph) as solver:
            result = updater.compare(args, self.wheels)
        self.assertEqual(solver.call_count, 2)
        left, right = [r["options"]["1.9.1"]["review_id"] for r in result["projects"]]
        self.assertNotEqual(left, right)

    def test_extras_and_conditional_transitives_survive_repin(self):
        self.pin.write_bytes(b'Trail-Map[gps]==1.8.0 ; python_version >= "3.11"\n')
        wheel(self.wheels, "trail-map", "1.8.0", "leaf==3.0", extra="Provides-Extra: gps\n")
        wheel(self.wheels, "geo", "1.0")
        wheel(
            self.wheels,
            "trail-map",
            "1.9.1",
            'geo==1.0 ; extra == "gps"',
            'never==1.0 ; python_version < "3.0"',
            extra="Provides-Extra: gps\n",
        )
        row = run(self.wheels, [self.first], "--candidate", "1.9.1")["projects"][0]
        changes = row["options"]["1.9.1"]["resolved_changes"]
        self.assertIn({"name": "geo", "from": None, "to": "1.0"}, changes)
        self.assertIn({"name": "leaf", "from": "3.0", "to": None}, changes)

    def test_dropped_extra_blocks_only_the_affected_checkout(self):
        self.pin.write_bytes(b"Trail_Map[Use_Gps]==1.8.0\n")
        for version in ("1.8.0", "1.9.1"):
            wheel(self.wheels, "trail-map", version, extra="Provides-Extra: use-gps\n")
        other = self.base / "plain"
        other.mkdir()
        (other / updater.PIN).write_bytes(b"trail-map==1.8.0\n")
        plan = run(
            self.wheels, [self.first, other], "--candidate", "1.9.1", "--candidate", "1.10.0"
        )
        self.assertEqual(plan["highest_common"], "1.9.1")
        gps, plain = [row["options"]["1.10.0"] for row in plan["projects"]]
        self.assertEqual(gps["status"], "blocked")
        self.assertIn("use-gps", gps["reason"])
        self.assertNotIn("review_id", gps)
        self.assertEqual(plain["status"], "planned")

    def test_extra_required_by_active_source_survives_other_constraints(self):
        (self.first / "requirements.in").write_text(
            'trail-map[opt]>=1.8\ntrail-map[old] ; python_version < "3"\n'
        )
        (self.first / "pyproject.toml").write_text('[project]\ndependencies = ["trail-map[gps]"]\n')
        wheel(self.wheels, "trail-map", "1.8.0", extra="Provides-Extra: gps\nProvides-Extra: opt\n")
        wheel(self.wheels, "trail-map", "1.9.1", extra="Provides-Extra: opt\n")
        plan = run(self.wheels, [self.first], "--candidate", "1.9.1", code=1)
        option = plan["projects"][0]["options"]["1.9.1"]
        self.assertEqual(option["status"], "blocked")
        self.assertIn("gps", option["reason"])
        self.assertNotIn("old", option["reason"])

    def test_missing_baseline_extra_does_not_report_unchanged(self):
        self.pin.write_bytes(b"trail-map[gps]==1.8.0\n")
        plan = run(self.wheels, [self.first], "--candidate", "1.8.0", code=1)
        self.assertIsNone(plan["highest_common"])
        row = plan["projects"][0]
        self.assertEqual(row["status"], "blocked")
        self.assertIn("gps", row["reason"])

    def test_explicit_partial_apply_with_blocked_peer(self):
        flags = ("--candidate", "1.10.0")
        roots = [self.first, self.second]
        old = updater.snapshot(self.second)
        rows = run(self.wheels, roots, *flags, code=1)["projects"]
        receipt = rows[0]["options"]["1.10.0"]["review_id"]
        result = run(self.wheels, roots, *flags, "--apply", receipt, code=1)
        self.assertIsNone(result["highest_common"])
        self.assertEqual(result["projects"][0]["options"]["1.10.0"]["status"], "applied")
        self.assertEqual(updater.snapshot(self.second), old)

    def test_new_named_lock_revokes_the_whole_approved_batch(self):
        roots = [self.first, self.third]
        flags = ("--candidate", "1.9.1")
        rows = run(self.wheels, roots, *flags)["projects"]
        approvals = [r["options"]["1.9.1"]["review_id"] for r in rows]
        lock = self.third / "pylock.production.toml"
        lock.write_bytes(b'lock-version = "1.0"\ncreated-by = "fixture"\npackages = []\n')
        before = {f: f.read_bytes() for root in roots for f in root.iterdir()}
        result = run(
            self.wheels, roots, *flags, "--apply", approvals[0], "--apply", approvals[1], code=1
        )
        self.assertIn("No writes", result["apply_error"])
        self.assertIn(lock.name, result["projects"][1]["reason"])
        self.assertEqual({f: f.read_bytes() for root in roots for f in root.iterdir()}, before)

    def test_default_and_named_locks_are_distinct_from_documentation(self):
        (self.first / "pylock.notes.txt").touch()
        self.assertEqual(set(updater.snapshot(self.first)), {"requirements.txt"})
        for name in ("pylock.toml", "pylock.worker-2.toml", "pylock.服务.toml"):
            lock = self.first / name
            lock.touch()
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "native updater"):
                updater.snapshot(self.first)
            lock.unlink()

    def test_interpreter_marker_selects_the_common_release(self):
        (self.third / "pyproject.toml").write_text(
            '[project]\nname = "cli"\nversion = "1.0"\n'
            "dependencies = [\"trail-map<1.10 ; python_version < '3.12'\"]\n"
        )
        plan = run(
            self.wheels, [self.first, self.third], "--candidate", "1.9.1", "--candidate", "1.10.0"
        )
        expected = "1.9.1" if sys.version_info < (3, 12) else "1.10.0"
        self.assertEqual(plan["highest_common"], expected)
        self.assertEqual(plan["projects"][0]["options"]["1.10.0"]["status"], "planned")

    def test_new_policy_during_write_stops_publication(self):
        project = updater.inspect(self.first, "trail-map")
        (self.first / "requirements.in").write_text("trail-map<1.9")
        with self.assertRaisesRegex(ValueError, "changed"):
            updater.publish([(project, "1.9.1", {})])
        self.assertEqual(self.pin.read_bytes(), project.files[updater.PIN])

    def test_conditional_conflict_reason_has_no_raw_resolver_log(self):
        log = (
            "A long log with confidential data\n"
            '    legacy 1.0 depends on trail-map!=1.2, <2 and >=1; python_version >= "3.11"\n'
            "ERROR: ResolutionImpossible"
        )
        msg = updater.reason(log)
        self.assertIn("legacy 1.0 requires trail-map!=1.2, <2 and >=1", msg)
        self.assertNotIn("confidential", msg)
