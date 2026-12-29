"""Compare Python pins across checkouts and apply reviewed, wheel-tested changes."""

import argparse
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from email.parser import BytesParser
from email.policy import default
from functools import lru_cache
from pathlib import Path
from zipfile import BadZipFile, ZipFile

try:
    import tomllib

    from packaging.markers import UndefinedComparison, UndefinedEnvironmentName
    from packaging.requirements import Requirement
    from packaging.specifiers import SpecifierSet
    from packaging.utils import canonicalize_name, parse_wheel_filename
    from packaging.version import Version
except ImportError:
    raise SystemExit("Python mode needs Python 3.11+ with pip and packaging >=23.2") from None

# Load the bundled file helpers even under python -I.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from update import InvalidManifest, fingerprint, replace_file

PIN = "requirements.txt"
INPUTS = (PIN, "requirements.in", "pyproject.toml")
OTHER_LOCKS = ("uv.lock", "poetry.lock", "pdm.lock", "Pipfile.lock")
PYLOCK = re.compile(r"pylock(?:\.[^.]+)?\.toml", re.IGNORECASE)
STABLE = r"(?:0|[1-9]\d*)(?:\.(?:0|[1-9]\d*))+"
EXACT = re.compile(rf"^\s*[\w.-]+(?:\[[^]]+\])?\s*==\s*({STABLE})\s*(?=;|$)", re.ASCII)


def requirement(text):
    if not isinstance(text, str):
        raise InvalidManifest("Expected a requirement string")
    try:
        req = Requirement(text)
    except ValueError:
        raise ValueError("Invalid requirement") from None
    if req.url:
        raise ValueError("Direct references require a separate review")
    return req


def active(req):
    try:
        return not req.marker or req.marker.evaluate()
    except (KeyError, UndefinedComparison, UndefinedEnvironmentName) as exc:
        raise ValueError("Unsupported environment marker") from exc


def snapshot(root):
    # PEP 751 allows separate deployment locks such as pylock.worker.toml.
    # Recheck on apply as a new lock can invalidate an earlier plan.
    with os.scandir(root) as entries:
        for entry in entries:
            if PYLOCK.fullmatch(entry.name):
                raise ValueError(f"Use the native updater for {entry.name}")
    files = {}
    for name in (*INPUTS, *OTHER_LOCKS):
        path = root / name
        if not os.path.lexists(path):
            continue
        if name in OTHER_LOCKS:
            raise ValueError(f"Use the native updater for {name}")
        if not stat.S_ISREG(path.lstat().st_mode):
            raise ValueError(f"Expected a regular {name}")
        files[name] = path.read_bytes()
    if PIN not in files:
        raise ValueError(f"Missing {PIN}")
    return files


def active_lines(raw, label):
    """Keep original character offsets, including CRLF and non-ASCII comments."""
    offset = 0
    for number, line in enumerate(raw.decode("utf-8").splitlines(keepends=True), 1):
        text = re.split(r"(?<!\S)#", line, maxsplit=1)[0].rstrip()
        if text:
            try:
                req = requirement(text)
                if active(req):
                    yield req, offset, text, f"{label}:{number}"
            except ValueError:
                raise ValueError(f"Unsupported requirement at {label}:{number}") from None
        offset += len(line)


def contracts(files):
    """Preserve source constraints even when editing a generated pin."""
    for req, _, _, source in active_lines(files.get("requirements.in", b""), "requirements.in"):
        yield req, source
    if "pyproject.toml" not in files:
        return
    config = tomllib.loads(files["pyproject.toml"].decode("utf-8"))
    project = config.get("project", {})
    if not isinstance(project, dict) or not isinstance(project.get("dynamic", []), list):
        raise InvalidManifest("Invalid pyproject.toml project table")
    if any(key in project.get("dynamic", []) for key in ("dependencies", "requires-python")):
        raise ValueError("Expected static project dependencies")
    requires = project.get("requires-python", "")
    if not isinstance(requires, str) or not SpecifierSet(requires).contains(sys.version.split()[0]):
        raise ValueError(f"This interpreter does not satisfy requires-python {requires}")
    deps = project.get("dependencies", [])
    if not isinstance(deps, list):
        raise InvalidManifest("Expected a project.dependencies array")
    for number, text in enumerate(deps):
        req = requirement(text)
        if active(req):
            yield req, f"pyproject.toml project.dependencies[{number}]"


@dataclass
class Project:
    root: Path
    files: dict
    pin: str
    span: tuple[int, int]
    location: str
    constraints: list[tuple[Requirement, str]]

    def changed(self, version):
        raw = self.files[PIN].decode("utf-8")
        start, end = self.span
        return (raw[:start] + version + raw[end:]).encode("utf-8")


def inspect(root, name):
    files = snapshot(root)
    targets = []
    for req, pos, line, where in active_lines(files[PIN], PIN):
        if canonicalize_name(req.name) != name:
            continue
        match = EXACT.match(line)
        if not match:
            raise ValueError(f"Expected one stable == pin at {where}")
        start, end = match.span(1)
        targets.append((match[1], (pos + start, pos + end), where))
    if not targets:
        return None
    if len(targets) != 1:
        raise ValueError("Multiple active pins refer to this distribution")
    return Project(root, files, *targets[0], list(contracts(files)))


def stage_wheels(source, folder):
    """Use a private snapshot of local wheels only, without index pages or sdists."""
    folder.mkdir()
    if not source.is_dir():
        raise ValueError("Expected a wheelhouse directory")
    for src in sorted(source.glob("*.whl")):
        if not stat.S_ISREG(src.lstat().st_mode):
            raise ValueError("Expected regular wheel files")
        parse_wheel_filename(src.name)
        copy = folder / src.name
        shutil.copyfile(src, copy)
        # --no-index alone does not exclude direct references in wheel metadata.
        with ZipFile(copy) as archive:
            headers = [
                item for item in archive.infolist() if item.filename.endswith(".dist-info/METADATA")
            ]
            if len(headers) != 1 or headers[0].file_size > 8_000_000:
                raise ValueError("Invalid or oversized wheel metadata")
            metadata = BytesParser(policy=default).parsebytes(archive.read(headers[0]))
            for text in metadata.get_all("Requires-Dist", []):
                requirement(str(text))
    if not any(folder.iterdir()):
        raise ValueError("The wheelhouse has no wheels")


def reason(log):
    # Show a conflicting edge if pip reports one. Never echo the full log.
    edges = []
    for line in log.splitlines():
        hit = re.fullmatch(
            r"([\w.-]+) ([\w.+!-]+) depends on ([\w.<>!=~*+,\[\] -]+)",
            line.partition(";")[0].strip(),
        )
        if hit:
            edges.append(f"{hit[1]} {hit[2]} requires {hit[3]}")
    if "ResolutionImpossible" in log:
        return "Dependency conflict" + (" with " + ", ".join(edges[:3]) if edges else "")
    missing = re.search(r"No matching distribution found for ([\w.-]+)", log)
    if missing:
        return f"No compatible wheel for {missing[1]}"
    if "No module named pip" in log:
        return "Install pip in this interpreter to run offline resolution"
    return "Offline pip resolution failed"


def resolve(project, name, version, solve):
    for req, source in project.constraints:
        if canonicalize_name(req.name) == name and not req.specifier.contains(version):
            raise ValueError(f"{source} requires {req}")
    entries = [req for req, _, _, _ in active_lines(project.changed(version), PIN)]
    entries.extend(req for req, _ in project.constraints)
    graph = solve("".join(f"{req}\n" for req in entries))
    if name not in graph or Version(graph[name]["version"]) != Version(version):
        raise ValueError("Resolver did not select the requested release")
    return graph


def pip_graph(wheels, requirements):
    with tempfile.TemporaryDirectory(dir=wheels.parent) as temp:
        cwd = Path(temp)
        # Write only parsed, active requirements. Do not pass through pip directives.
        (cwd / "plan.in").write_text(requirements, encoding="utf-8")
        command = [
            sys.executable,
            "-I",
            "-B",
            "-m",
            "pip",
            "--isolated",
            "--disable-pip-version-check",
            "--no-input",
            "--no-cache-dir",
            "install",
            "--dry-run",
            "--ignore-installed",
            "--no-index",
            "--only-binary=:all:",
            "--find-links",
            wheels.as_uri(),
            "--report",
            "report.json",
            "-r",
            "plan.in",
        ]
        run = subprocess.run(
            command,
            cwd=cwd,
            check=False,
            env={"PATH": os.defpath, "HOME": temp, "PIP_CONFIG_FILE": os.devnull},
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=90,
        )
        if run.returncode:
            raise ValueError(reason(run.stdout.decode("utf-8", "replace")))
        report = json.loads((cwd / "report.json").read_bytes())
    if report.get("version") != "1":
        raise ValueError("Expected pip's v1 installation report")
    graph = {}
    try:
        for item in report["install"]:
            meta = item["metadata"]
            # pip may exit successfully after warning that a requested extra is absent.
            name = canonicalize_name(meta["name"])
            requested = {canonicalize_name(x) for x in item.get("requested_extras", [])}
            provided = {canonicalize_name(x) for x in meta.get("provides_extra", [])}
            missing = sorted(requested - provided)
            if missing:
                raise ValueError(
                    f"{name} {meta['version']} lacks requested extras: {', '.join(missing)}"
                )
            graph[name] = {
                "version": meta["version"],
                "sha256": item["download_info"]["archive_info"]["hashes"]["sha256"],
            }
    except KeyError:
        raise ValueError("Missing version or wheel digest in pip report") from None
    return graph


def review(project, name, target, current, solve, allow_major):
    old, new = Version(project.pin), Version(target)
    if new < old:
        raise ValueError("Refusing to downgrade")
    if new.major != old.major and not allow_major:
        raise ValueError("Major upgrade requires --allow-major")
    if old == new:
        return {"status": "unchanged"}
    graph = resolve(project, name, target, solve)
    changes = [
        {
            "name": dist,
            "from": current.get(dist, {}).get("version"),
            "to": graph.get(dist, {}).get("version"),
        }
        for dist in sorted(current.keys() | graph.keys())
        if current.get(dist) != graph.get(dist)
    ]
    data = json.dumps([sys.version, sys.platform, current, graph], sort_keys=True).encode()
    before = [key.encode() + b"\0" + value for key, value in sorted(project.files.items())]
    receipt = fingerprint(
        project.root, [b"python-pins-v1", *before], [project.changed(target), data]
    )
    return {"status": "planned", "review_id": receipt, "resolved_changes": changes}


FAILURES = (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired)


def publish(approved):
    """Recheck each selected checkout just before writing. Undo our own writes on failure."""
    written = []
    try:
        for project, target, _ in approved:
            if snapshot(project.root) != project.files:
                raise ValueError("Inputs changed after planning")
            path = project.root / PIN
            new = project.changed(target)
            replace_file(path, new)
            written.append((project, new))
        for _, _, row in approved:
            row["status"] = "applied"
    except BaseException:
        recovery = []
        for project, new in reversed(written):
            path = project.root / PIN
            try:
                if not stat.S_ISREG(path.lstat().st_mode) or path.read_bytes() != new:
                    raise ValueError("File changed during rollback")
                replace_file(path, project.files[PIN])
            except (OSError, ValueError):
                recovery.append(str(path))
        if recovery:
            raise ValueError(f"Manual recovery required for {recovery}") from None
        raise


def compare(args, wheels):
    # Only share identical resolver inputs within this snapshot. Authorizations
    # remain per checkout, even when two dependency graphs are the same.
    @lru_cache(maxsize=128)
    def solve(requirements):
        return pip_graph(wheels, requirements)

    rows, plans, roots = [], {}, set()
    common = set(args.candidate)
    participants = 0
    for path in args.projects:
        try:
            root = path.resolve()
            if root in roots:
                continue
            roots.add(root)
            project = inspect(root, args.name)
            if project is None:
                rows.append({"project": str(root), "status": "skipped", "reason": "No active pin"})
                continue
            current = resolve(project, args.name, project.pin, solve)
        except FAILURES as exc:
            common.clear()
            rows.append({"project": str(path), "status": "blocked", "reason": f"Baseline: {exc}"})
            continue
        participants += 1
        options = {}
        for target in args.candidate:
            try:
                option = review(project, args.name, target, current, solve, args.allow_major)
            except FAILURES as exc:
                option = {"status": "blocked", "reason": str(exc)}
                common.discard(target)
            if "review_id" in option:
                plans[option["review_id"]] = (project, target, option)
            options[target] = option
        rows.append(
            {"project": str(root), "pin": project.location, "from": project.pin, "options": options}
        )

    candidates = [v for v in args.candidate if v in common and participants]
    result = {
        "dependency": args.name,
        "python": sys.version.split()[0],
        "projects": rows,
        "highest_common": candidates[0] if candidates else None,
    }
    if args.apply:
        unmatched = set(args.apply).difference(plans)
        if unmatched:
            result["apply_error"] = f"{len(unmatched)} stale or unknown review ID(s). No writes."
        else:
            try:
                publish([plans[key] for key in dict.fromkeys(args.apply)])
            except FAILURES as exc:
                result["apply_error"] = str(exc)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name", help="Distribution name")
    parser.add_argument("projects", type=Path, nargs="+")
    parser.add_argument(
        "--candidate",
        action="append",
        required=True,
        metavar="VERSION",
        help="Stable release to compare. Repeat to try alternatives.",
    )
    parser.add_argument(
        "--wheelhouse", type=Path, required=True, help="Trusted local wheel directory"
    )
    parser.add_argument("--allow-major", action="store_true")
    parser.add_argument("--apply", action="append", default=[], metavar="REVIEW_ID")
    args = parser.parse_args(argv)
    try:
        args.name = canonicalize_name(args.name, validate=True)
        if any(not re.fullmatch(STABLE, v, re.ASCII) for v in args.candidate):
            parser.error("Supply numeric releases such as 2.1 or 2.1.4")
        args.candidate = sorted(dict.fromkeys(args.candidate), key=Version, reverse=True)
    except ValueError:
        parser.error("Invalid distribution name or version")
    if args.apply and (
        len(args.candidate) != 1
        or any(not re.fullmatch(r"[0-9a-f]{64}", item) for item in args.apply)
    ):
        parser.error("Use a single --candidate and the full review ID for each --apply")
    with tempfile.TemporaryDirectory(prefix="python-plan-") as temp:
        wheels = Path(temp).resolve() / "wheels"
        try:
            stage_wheels(args.wheelhouse, wheels)
        except (*FAILURES, BadZipFile) as exc:
            parser.error(str(exc))
        report = compare(args, wheels)
    print(json.dumps(report, indent=2))
    return int("apply_error" in report or report["highest_common"] is None)


if __name__ == "__main__":
    sys.exit(main())
