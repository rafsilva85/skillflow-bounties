"""Prepare independent Cargo.lock updates with Cargo's offline resolver."""

import argparse
import difflib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

CRATES_IO = "registry+https://github.com/rust-lang/crates.io-index"
VERSION = re.compile(r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}")


def run(root, *command, data=None):
    proc = subprocess.run(
        command, cwd=root, input=data, capture_output=True, timeout=120, check=False
    )
    if proc.returncode:
        detail = proc.stderr.decode(errors="replace").strip() or "command failed"
        raise ValueError(f"{command[0]} {command[1]}: {detail[:800]}")
    return proc.stdout


def clean(root):
    if run(root, "git", "rev-parse", "--show-prefix").strip():
        raise ValueError("pass the top-level Git checkout")
    if run(root, "git", "status", "--porcelain", "--untracked-files=no"):
        raise ValueError("commit or set aside tracked changes before planning")


def snapshot(root, dest):
    """Copy tracked regular files only. Preserve Cargo's target discovery."""
    clean(root)
    records = run(root, "git", "ls-files", "--stage", "-z").split(b"\0")
    paths = []
    for entry in filter(None, records):
        meta, name = entry.split(b"\t", 1)
        if meta.split()[0] not in {b"100644", b"100755"}:
            raise ValueError("symlinks and submodules are unsupported")
        path = Path(os.fsdecode(name))
        if ".." in path.parts or path.is_absolute():
            raise ValueError("invalid tracked path")
        paths.append(path)
    if not {Path("Cargo.toml"), Path("Cargo.lock")}.issubset(paths):
        raise ValueError("a tracked root Cargo.toml and Cargo.lock are required")
    for path in paths:
        source = root / path
        if source.resolve(strict=True) != source or not source.is_file():
            raise ValueError("expected a regular tracked file")
        target = dest / path
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)


def packages(lock):
    return {
        (p["name"], p["version"], p.get("source", "workspace"))
        for p in tomllib.loads(lock.decode())["package"]
    }


def versions(items, name):
    matches = [(v, s) for n, v, s in items if n == name]
    if any(s != CRATES_IO for _, s in matches):
        raise ValueError("package also has a path, Git or alternate registry source")
    return sorted(v for v, _ in matches)


def semver(version):
    if not VERSION.fullmatch(version):
        raise ValueError("expected a stable major.minor.patch version")
    return tuple(map(int, version.split(".")))


def review(root, crate, previous, target):
    with tempfile.TemporaryDirectory(prefix="cargo-review-") as tmp:
        stage = Path(tmp)
        snapshot(root, stage)
        path = stage / "Cargo.lock"
        original = path.read_bytes()
        before = packages(original)
        available = versions(before, crate)
        if not available:
            return {"state": "absent"}, None
        if previous is None and len(available) != 1:
            raise ValueError(f"choose --from among {available}")
        old = previous or available[0]
        if old not in available:
            return {"state": "version-absent", "versions": available}, None
        if old == target:
            return {"state": "current"}, None
        if semver(old) > semver(target):
            raise ValueError("refusing a downgrade")

        # Reject stale or incomplete lockfiles before attempting to change them.
        run(stage, "cargo", "metadata", "--format-version", "1", "--frozen")
        run(
            stage,
            "cargo",
            "update",
            "--offline",
            "-p",
            f"{crate}@{old}",
            "--precise",
            target,
        )
        run(stage, "cargo", "metadata", "--format-version", "1", "--frozen")
        updated = path.read_bytes()
        after = packages(updated)
        resolved = versions(after, crate)
        if old in resolved or target not in resolved:
            raise ValueError("resolver did not replace the requested version")
        if any(not data.endswith(b"\n") for data in (original, updated)):
            raise ValueError("expected newline-terminated lockfiles")
        patch = b"".join(
            difflib.diff_bytes(
                difflib.unified_diff,
                original.splitlines(True),
                updated.splitlines(True),
                fromfile=b"a/Cargo.lock",
                tofile=b"b/Cargo.lock",
            )
        )
        clean(root)
        if (root / "Cargo.lock").read_bytes() != original:
            raise ValueError("lockfile changed during planning")
        run(root, "git", "apply", "--check", "-", data=patch)
        return {
            "state": "ready",
            "from": old,
            "removed": sorted(before - after),
            "added": sorted(after - before),
        }, patch


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("crate")
    parser.add_argument("target")
    parser.add_argument("repos", nargs="+", type=Path)
    parser.add_argument("--from", dest="previous")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--out", type=Path, help="new directory for numbered patches")
    mode.add_argument(
        "--apply-reviewed", type=Path, help="one approved patch and checkout"
    )
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_-]*", args.crate):
        parser.error("invalid crate name")
    for version in (args.target, args.previous):
        if version is not None and not VERSION.fullmatch(version):
            parser.error("use stable major.minor.patch versions")
    if any(k in os.environ for k in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE")):
        parser.error("unset Git checkout overrides")
    roots = [p.resolve() for p in args.repos]
    if len(set(roots)) != len(roots):
        parser.error("duplicate checkout")
    if args.apply_reviewed and len(roots) != 1:
        parser.error("apply to one checkout at a time")
    if args.out:
        if any(args.out.resolve().is_relative_to(r) for r in roots):
            parser.error("keep the patch directory outside all input repositories")
        try:
            args.out.mkdir(mode=0o700)
        except OSError as exc:
            parser.error(str(exc))

    report = []
    for i, root in enumerate(roots, start=1):
        row = {"repo": str(root)}
        try:
            details, patch = review(root, args.crate, args.previous, args.target)
            if args.apply_reviewed:
                if not patch or args.apply_reviewed.read_bytes() != patch:
                    raise ValueError("review no longer matches a fresh update")
                run(root, "git", "apply", "-", data=patch)
                details["state"] = "applied"
            elif patch:
                dest = args.out / f"{i:03}.patch"
                with dest.open("xb") as f:
                    f.write(patch)
                details["patch"] = str(dest)
            row.update(details)
        except (
            OSError,
            ValueError,
            KeyError,
            TypeError,
            subprocess.TimeoutExpired,
        ) as exc:
            row.update(state="blocked", reason=str(exc))
        report.append(row)
    print(
        json.dumps(
            {"crate": args.crate, "target": args.target, "results": report}, indent=2
        )
    )
    return int(any(r["state"] == "blocked" for r in report))


if __name__ == "__main__":
    sys.exit(main())
