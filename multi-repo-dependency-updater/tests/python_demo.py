"""An offline, disposable three-repository example. Run from any working directory."""

import base64
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from zipfile import ZipFile, ZipInfo

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "python_update.py"


def wheel(folder, name, version, *requires, extra=""):
    """Build a minimal pure-Python wheel with metadata and no importable code."""
    stem = name.replace("-", "_") + "-" + version
    info = stem + ".dist-info/"
    data = {
        "METADATA": f"Metadata-Version: 2.2\nName: {name}\nVersion: {version}\n"
        + "".join(f"Requires-Dist: {req}\n" for req in requires)
        + extra
        + "\n",
        "WHEEL": "Wheel-Version: 1.0\nGenerator: demo\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
    }
    path = folder / f"{stem}-py3-none-any.whl"
    with ZipFile(path, "w") as archive:
        records = []
        for file, text in data.items():
            raw = text.encode()
            digest = base64.urlsafe_b64encode(hashlib.sha256(raw).digest()).rstrip(b"=").decode()
            records.append(f"{info}{file},sha256={digest},{len(raw)}")
            archive.writestr(ZipInfo(info + file), raw)
        archive.writestr(ZipInfo(info + "RECORD"), "\n".join([*records, info + "RECORD,,\n"]))
    return path


def fixtures(base):
    wheels = base / "local wheels"
    wheels.mkdir()
    for ver in ("3.0", "3.1"):
        wheel(wheels, "leaf", ver)
    for ver in ("1.8.0", "1.9.1", "1.10.0"):
        wheel(wheels, "trail-map", ver, "leaf==" + ("3.0" if ver == "1.8.0" else "3.1"))
    wheel(wheels, "legacy-bridge", "4.0", "trail-map<1.10")
    app, worker, cli = (base / name for name in ("api", "batch job", "cli"))
    for root in (app, worker, cli):
        root.mkdir()
        lines = "Trail_Map == 1.8.0  # local pin\r\n"
        if root == worker:
            lines += "legacy-bridge==4.0\r\n"
        (root / "requirements.txt").write_bytes(lines.encode())
    (cli / "pyproject.toml").write_text(
        '[project]\nname = "cli"\nversion = "1.0"\ndependencies = ["trail-map!=1.10.0"]\n',
        encoding="utf-8",
    )
    return wheels, (app, worker, cli)


def run(wheels, roots, *flags, code=0):
    proc = subprocess.run(
        [
            sys.executable,
            "-I",
            "-B",
            str(SCRIPT),
            "trail-map",
            *map(str, roots),
            "--wheelhouse",
            str(wheels),
            *flags,
        ],
        text=True,
        capture_output=True,
        check=False,
    )
    if proc.returncode != code:
        raise RuntimeError(proc.stdout + proc.stderr)
    return json.loads(proc.stdout)


def demo():
    with tempfile.TemporaryDirectory() as folder:
        wheels, roots = fixtures(Path(folder))
        files = [root / "requirements.txt" for root in roots]
        old = [f.read_bytes() for f in files]
        plan = run(wheels, roots, "--candidate", "1.9.1", "--candidate", "1.10.0")
        print("trail-map   1.10.0   1.9.1   Why 1.10.0 was blocked")
        for row in plan["projects"]:
            latest, common = (row["options"][v] for v in ("1.10.0", "1.9.1"))
            print(
                f"{Path(row['project']).name:11} {latest['status']:8} {common['status']:7}",
                latest.get("reason", ""),
            )
        print("Highest common candidate:", plan["highest_common"])
        if plan["highest_common"] != "1.9.1" or [f.read_bytes() for f in files] != old:
            raise RuntimeError("Unexpected preview")
        pick = plan["projects"][0]["options"]["1.9.1"]
        print("Proposed resolution:", json.dumps(pick["resolved_changes"]))
        flags = ("--candidate", "1.9.1")
        run(wheels, roots, *flags, "--apply", pick["review_id"])
        expected = [old[0].replace(b"1.8.0", b"1.9.1"), *old[1:]]
        if [f.read_bytes() for f in files] != expected:
            raise RuntimeError("Unexpected edits")
        repeat = run(wheels, roots, *flags)
        states = [r["options"]["1.9.1"]["status"] for r in repeat["projects"]]
        print("Re-plan after applying only api:", ", ".join(states))
        if states != ["unchanged", "planned", "planned"]:
            raise RuntimeError("Unexpected repeat result")


if __name__ == "__main__":
    demo()
