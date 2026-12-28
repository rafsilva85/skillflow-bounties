"""Use real Git and Cargo with an isolated, generated directory source."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "update.py"


def write(file, text):
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(text, encoding="utf-8")


def manifest(name, version):
    return f'[package]\nname = "{name}"\nversion = "{version}"\nedition = "2021"\n'


class UpdateTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.home = self.base / "home"
        self.vendor = self.base / "vendor"
        self.env = {
            k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "CARGO_"))
        }
        self.env.update(
            CARGO_HOME=str(self.home),
            CARGO_NET_OFFLINE="true",
            GIT_CONFIG_NOSYSTEM="1",
            GIT_CONFIG_GLOBAL=os.devnull,
        )
        write(
            self.home / "config.toml",
            '[source.crates-io]\nreplace-with = "fixtures"\n[source.fixtures]\n'
            f"directory = {json.dumps(str(self.vendor))}\n",
        )
        self.crate("1.0.0")
        self.out = self.base / "review"

    def crate(self, version):
        package = self.vendor / ("pocket-" + version)
        write(package / "Cargo.toml", manifest("pocket", version))
        write(
            package / "src/lib.rs",
            f'pub fn label() -> &\'static str {{ "{version}" }}\n',
        )
        write(package / ".cargo-checksum.json", '{"package":null,"files":{}}')

    def run_tool(self, cwd, *args, code=0):
        proc = subprocess.run(
            args,
            cwd=cwd,
            env=self.env,
            text=True,
            capture_output=True,
            timeout=60,
            check=False,
        )
        self.assertEqual(proc.returncode, code, proc.stderr + proc.stdout)
        return proc.stdout

    def commit(self, repo):
        self.run_tool(repo, "git", "add", "-A")
        self.run_tool(
            repo,
            "git",
            "-c",
            "user.name=Fixture",
            "-c",
            "user.email=test@example.org",
            "commit",
            "-qm",
            "fixture",
        )

    def workspace(self, name="consumer", requirement='"1"'):
        root = self.base / name
        write(
            root / "Cargo.toml",
            '[workspace]\nresolver = "2"\nmembers = ["app", "bridge"]\n',
        )
        write(
            root / "app/Cargo.toml",
            manifest("app", "0.1.0")
            + '[dependencies]\nbridge = {path = "../bridge"}\n',
        )
        write(
            root / "app/src/main.rs", 'fn main() { println!("{}", bridge::label()); }\n'
        )
        write(
            root / "bridge/Cargo.toml",
            manifest("bridge", "0.1.0")
            + "[dependencies]\n"
            + f"pocket = {requirement}\n",
        )
        write(root / "bridge/src/lib.rs", "pub use pocket::label;\n")
        self.run_tool(root, "git", "init", "-q")
        self.run_tool(root, "cargo", "generate-lockfile", "--offline")
        self.commit(root)
        return root

    def invoke(
        self, *repos, code=0, target="1.1.0", crate="pocket", review=None, extra=()
    ):
        mode = ("--apply-reviewed", review) if review else ("--out", self.out)
        raw = self.run_tool(
            self.base,
            sys.executable,
            SCRIPT,
            crate,
            target,
            *repos,
            *mode,
            *extra,
            code=code,
        )
        return json.loads(raw)["results"] if raw else None

    def test_independent_workspaces_and_review(self):
        a = self.workspace("clients east")
        b = self.workspace("clients west", '"=1.0.0"')
        c = self.workspace("clients remote")
        self.crate("1.1.0")
        original = (a / "Cargo.lock").read_bytes()
        reports = self.invoke(a, b, c, code=1)
        self.assertEqual([r["state"] for r in reports], ["ready", "blocked", "ready"])
        self.assertEqual(reports[0]["added"][0][:2], ["pocket", "1.1.0"])
        self.assertNotIn("patch", reports[1])
        self.assertEqual(
            sorted(f.name for f in self.out.iterdir()), ["001.patch", "003.patch"]
        )
        for root in (a, b, c):
            self.assertEqual((root / "Cargo.lock").read_bytes(), original)
        self.assertEqual(
            self.invoke(a, review=reports[0]["patch"])[0]["state"], "applied"
        )
        self.assertEqual(self.run_tool(a, "git", "diff", "--name-only"), "Cargo.lock\n")
        self.assertEqual(self.run_tool(a, "git", "diff", "--cached", "--name-only"), "")
        self.assertEqual(
            self.run_tool(
                a, "cargo", "run", "--offline", "--locked", "-q", "-p", "app"
            ).strip(),
            "1.1.0",
        )
        self.assertEqual((b / "Cargo.lock").read_bytes(), original)
        self.assertEqual((c / "Cargo.lock").read_bytes(), original)
        self.run_tool(a, "git", "add", "Cargo.lock")
        self.run_tool(
            a,
            "git",
            "-c",
            "user.name=Fixture",
            "-c",
            "user.email=test@example.org",
            "commit",
            "-qm",
            "accept",
        )
        self.out = self.base / "again"
        self.assertEqual(self.invoke(a)[0]["state"], "current")
        self.assertEqual(list(self.out.iterdir()), [])

    def test_tampered_patch_is_never_applied(self):
        a = self.workspace()
        self.crate("1.1.0")
        patch = Path(self.invoke(a)[0]["patch"])
        patch.write_bytes(patch.read_bytes() + b"# extra\n")
        result = self.invoke(a, code=1, review=patch)
        self.assertIn("no longer matches", result[0]["reason"])
        self.assertEqual(self.run_tool(a, "git", "diff"), "")

    def test_changed_checkout_after_review(self):
        a = self.workspace()
        self.crate("1.1.0")
        patch = self.invoke(a)[0]["patch"]
        write(a / "Cargo.lock", "pending local edits\n")
        self.assertEqual(self.invoke(a, review=patch, code=1)[0]["state"], "blocked")
        self.assertEqual((a / "Cargo.lock").read_text(), "pending local edits\n")

    def test_missing_target_in_offline_source(self):
        a = self.workspace()
        self.assertEqual(self.invoke(a, code=1)[0]["state"], "blocked")
        self.assertEqual(list(self.out.iterdir()), [])

    def test_no_downgrade(self):
        self.crate("1.1.0")
        a = self.workspace()
        self.assertIn("downgrade", self.invoke(a, code=1, target="1.0.0")[0]["reason"])

    def test_manifest_and_lock_disagree(self):
        a = self.workspace()
        self.crate("1.1.0")
        path = a / "bridge/Cargo.toml"
        write(path, path.read_text().replace('pocket = "1"', 'pocket = "=1.1.0"'))
        self.commit(a)
        # A stale lock must not look current or make --from look absent.
        for target, extra in [
            ("1.1.0", ()),
            ("1.0.0", ()),
            ("1.2.0", ("--from", "1.1.0")),
        ]:
            with self.subTest(target=target, extra=extra):
                self.out = self.base / f"review-{target}"
                result = self.invoke(a, code=1, target=target, extra=extra)
                self.assertIn("cargo metadata", result[0]["reason"])
                self.assertFalse(list(self.out.iterdir()))

    def test_new_dependency_missing_from_lock_does_not_skip_checkout(self):
        stale = self.workspace("stale")
        good = self.workspace("good")
        path = stale / "bridge/Cargo.toml"
        original = path.read_text()
        write(path, original.split("[dependencies]")[0])
        self.run_tool(stale, "cargo", "generate-lockfile", "--offline")
        write(path, original)
        self.commit(stale)
        self.crate("1.1.0")
        results = self.invoke(stale, good, code=1)
        self.assertEqual([r["state"] for r in results], ["blocked", "ready"])
        self.assertIn("cargo metadata", results[0]["reason"])
        self.assertEqual([p.name for p in self.out.iterdir()], ["002.patch"])
        for repo in (stale, good):
            self.assertEqual(self.run_tool(repo, "git", "status", "--porcelain"), "")

    def test_path_package_is_not_a_registry_update(self):
        a = self.workspace()
        reason = self.invoke(a, crate="bridge", code=1)[0]["reason"]
        self.assertIn("path", reason)

    def test_skip_wrong_starting_version(self):
        a = self.workspace()
        self.assertEqual(
            self.invoke(a, extra=("--from", "1.0.3"))[0]["state"], "version-absent"
        )

    def test_package_absent(self):
        self.assertEqual(
            self.invoke(self.workspace(), crate="elsewhere")[0]["state"], "absent"
        )

    def test_multiple_versions_require_selection(self):
        self.crate("2.0.0")
        a = self.workspace(
            requirement='"1"\nnext = { package = "pocket", version = "2" }'
        )
        self.crate("1.1.0")
        self.assertIn("--from", self.invoke(a, code=1)[0]["reason"])
        self.out = self.base / "selected"
        r = self.invoke(a, extra=("--from", "1.0.0"))[0]
        self.assertEqual(r["state"], "ready")
        self.assertEqual([item[:2] for item in r["removed"]], [["pocket", "1.0.0"]])

    def test_nonroot_or_missing_lock(self):
        a = self.workspace()
        (a / "Cargo.lock").unlink()
        self.commit(a)
        result = self.invoke(a / "app", a, code=1)
        self.assertIn("top-level", result[0]["reason"])
        self.assertIn("tracked root", result[1]["reason"])

    def test_output_and_input_guards(self):
        a = self.workspace()
        self.out.mkdir()
        self.invoke(a, code=2)
        self.out = a / "review"
        self.invoke(a, code=2)
        self.assertFalse(self.out.exists())
        self.out = self.base / "other"
        self.invoke(a, a / ".", code=2)
        self.invoke(a, target="latest", code=2)
        self.invoke(a, crate="bad@name", code=2)
        self.invoke(a, self.base, review=self.out, code=2)
        self.assertFalse(self.out.exists())

    @unittest.skipIf(os.name == "nt", "symlink creation may require privileges")
    def test_link_in_snapshot(self):
        a = self.workspace()
        (a / "alias").symlink_to("Cargo.lock")
        self.commit(a)
        self.assertIn("symlinks", self.invoke(a, code=1)[0]["reason"])


if __name__ == "__main__":
    unittest.main()
