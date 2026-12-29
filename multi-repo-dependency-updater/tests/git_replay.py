"""Black-box test that uses disposable Git checkouts and local fixture wheels only."""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from python_demo import SCRIPT, wheel

if not __debug__:
    raise SystemExit("Use a Python interpreter without -O")


def git(root, *command):
    return subprocess.check_output(
        ["git", "-c", "core.hooksPath=" + os.devnull, "-c", "core.autocrlf=false", *command],
        env={
            "PATH": os.environ["PATH"],
            "HOME": str(root.parent),
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
        },
        stderr=subprocess.PIPE,
        cwd=root,
        timeout=20,
    )


def read(root):
    return (
        git(root, "write-tree"),
        {
            p.name: (p.read_bytes(), p.stat().st_mode & 0o777)
            for p in root.iterdir()
            if p.name != ".git"
        },
    )


def trial(base):
    wheels = base / "wheel house"
    wheels.mkdir()
    wheel(wheels, "api-core", "1.9.5", "data-layer==4.0")
    wheel(wheels, "api-core", "1.9.7", "data-layer==4.1")
    wheel(wheels, "api-core", "1.10.1", "data-layer==4.2")
    for version in ["4.0", "4.1", "4.2"]:
        wheel(wheels, "data-layer", version)
    wheel(wheels, "bridge", "1.0", "api-core<1.10")
    roots = []
    for n in range(24):
        root = base / f"服务 {n:02d}"
        root.mkdir()
        git(root, "init", "-q")
        pin = root / "requirements.txt"
        body = '# 用户注释\r\nAPI.Core == 1.9.5 ; python_version >= "3.11"  # old layout\r\n'
        if n in (10, 17):
            body += "bridge==1.0\r\n"
        if n in (8, 20):
            (root / "requirements.in").write_text("api-core!=1.10.1\n")
        pin.write_bytes(body.encode())
        pin.chmod(0o640)
        (root / "memo").write_text("already staged")
        git(root, "add", ".")
        (root / "memo").write_text("local edits")
        (root / "untracked").write_text("must stay untracked")
        roots.append(root)

    def call(*args, expect=0):
        result = subprocess.run(
            [
                sys.executable,
                "-I",
                "-B",
                str(SCRIPT),
                "api_core",
                *roots,
                "--wheelhouse",
                wheels,
                *args,
            ],
            text=True,
            capture_output=True,
            timeout=240,
            check=False,
        )
        assert result.returncode == expect, (result.returncode, result.stderr, result.stdout[:256])
        return json.loads(result.stdout)

    old = list(map(read, roots))
    choices = ["--candidate", "1.9.7"]
    plan = call(*choices, "--candidate", "1.10.1")
    assert plan["highest_common"] == "1.9.7" and old == list(map(read, roots))
    opt = [r["options"] for r in plan["projects"]]
    assert [i for i, r in enumerate(opt) if r["1.10.1"]["status"] == "blocked"] == [8, 10, 17, 20]
    receipts = [r["1.9.7"]["review_id"] for r in opt]
    assert len(set(receipts)) == 24
    print(
        "Preview pass. 24 unique receipts, 0 changed files. Eligible 20/24 at 1.10.1 and 24/24 at 1.9.7."
    )
    approved = [0, 2, 8, 10, 11, 15, 17, 22, 23]
    choices.extend(v for i in approved for v in ("--apply", receipts[i]))
    report = call(*choices)
    assert [
        i for i, r in enumerate(report["projects"]) if r["options"]["1.9.7"]["status"] == "applied"
    ] == approved
    after = list(map(read, roots))
    for i, (old_tree, old_files) in enumerate(old):
        tree, files = after[i]
        assert tree == old_tree
        if i in approved:
            data, mode = old_files["requirements.txt"]
            old_files["requirements.txt"] = (data.replace(b"1.9.5", b"1.9.7"), mode)
        assert files == old_files and git(roots[i], "ls-files", "--others") == b"untracked\n"
    print("Apply pass. 9 selected files changed, 15 checkouts untouched. All 24 indices intact.")
    print(
        "CRLF, file modes, Unicode paths, comments, markers, unrelated edits and untracked files intact."
    )
    stale = call(*choices, expect=1)
    assert "apply_error" in stale and after == list(map(read, roots))
    states = [p["options"]["1.9.7"]["status"] for p in stale["projects"]]
    assert states.count("unchanged") == 9 and states.count("planned") == 15
    print("Stale batch rejected. 9 unchanged, 15 planned, no additional writes.")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="checkouts-") as d:
        trial(Path(d).resolve())
