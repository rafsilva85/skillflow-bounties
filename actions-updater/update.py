"""Preview an Actions pin update across checkouts, apply to one reviewed tree."""
import argparse
import difflib
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

import yaml


def mapping(node):
    if not isinstance(node, yaml.MappingNode):
        raise ValueError("expected a YAML mapping")
    fields = {}
    for key, value in node.value:
        if not isinstance(key, yaml.ScalarNode) or key.value == "<<":
            raise ValueError("complex or merged keys need review")
        name = key.value.lower()
        if name in fields:
            raise ValueError(f"duplicate key at line {key.start_mark.line + 1}")
        fields[name] = value
    return fields


def references(source):
    # BaseLoader preserves literal keys like "on". Never construct YAML objects.
    for event in yaml.parse(source, Loader=yaml.BaseLoader):
        if getattr(event, "anchor", None) or getattr(event, "tag", None):
            raise ValueError("YAML anchors, aliases and tags need review")
    workflow = mapping(yaml.compose(source, Loader=yaml.BaseLoader))
    if "jobs" not in workflow:
        raise ValueError("missing jobs")
    for job in mapping(workflow["jobs"]).values():
        fields = mapping(job)
        if "uses" in fields:
            yield fields["uses"]
        if "steps" in fields:
            if not isinstance(fields["steps"], yaml.SequenceNode):
                raise ValueError("expected a list of steps")
            for step in fields["steps"].value:
                action = mapping(step).get("uses")
                if action is not None:
                    yield action


def identity(action):
    owner, repo, *path = action.split("/")
    return owner.lower(), repo.lower(), path


def rewrite(source, target, old, new):
    changes, rows = [], []
    for node in references(source):
        if not isinstance(node, yaml.ScalarNode):
            raise ValueError("expected a literal uses value")
        value = node.value
        if value.startswith(("./", "docker://")):
            continue
        name, sep, ref = value.partition("@")
        line = node.start_mark.line + 1
        if (not sep or not ref or "/" not in name or "$" in value
                or "@" in ref or value != value.strip()):
            raise ValueError(f"unsupported reference at line {line}")
        if identity(name) != identity(target):
            continue
        if ref not in (old, new):
            raise ValueError(f"unexpected revision at line {line}")
        start, end = node.start_mark.index, node.end_mark.index
        raw = source[start:end]
        if raw not in (value, "'" + value + "'", '"' + value + '"'):
            raise ValueError(f"nonliteral spelling at line {line}")
        rows.append({"line": line, "from": ref, "to": new})
        if ref == old:
            pos = start + raw.index("@") + 1
            changes.append((pos, pos + len(ref)))
    for start, end in sorted(changes, reverse=True):
        source = source[:start] + new + source[end:]
    return source, rows


def patch_for(path, before, after):
    # Git counts LF only. Preserve CRLF and missing final newlines.
    def lines(text):
        parts = text.split("\n")
        return [s + "\n" for s in parts[:-1]] + ([parts[-1]] if parts[-1] else [])

    diff = difflib.unified_diff(lines(before), lines(after), "a/" + path, "b/" + path)
    return "".join(s if s.endswith("\n") else s + "\n\\ No newline at end of file\n"
                   for s in diff)


def git(root, *args, data=None):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return subprocess.run(["git", *args], cwd=root, env=env, input=data,
                          capture_output=True, check=True).stdout


def plan(root, target, old, new):
    if (git(root, "rev-parse", "--is-inside-work-tree") != b"true\n"
            or git(root, "rev-parse", "--show-prefix") != b"\n"):
        raise ValueError("provide the root of a Git working tree")
    folder = root / ".github" / "workflows"
    if folder.parent.is_symlink() or folder.is_symlink():
        raise ValueError("symlinked workflow directory")
    report = {"repo": str(root), "target": target, "status": "absent", "uses": []}
    snapshot = [str(root), git(root, "rev-parse", "HEAD").decode().strip(), target, old, new]
    patches = []
    files = sorted(folder.iterdir()) if folder.is_dir() else []
    for file in files:
        if file.suffix.lower() not in (".yaml", ".yml"):
            continue
        if (file.is_symlink() or not file.is_file()
                or not re.fullmatch(r"[\w.-]+", file.name, re.ASCII)):
            raise ValueError("unsupported workflow path")
        name = file.relative_to(root).as_posix()
        data = file.read_bytes()
        snapshot.append([name, hashlib.sha256(data).hexdigest()])
        try:
            source = data.decode("utf-8")
            updated, rows = rewrite(source, target, old, new)
        except (yaml.YAMLError, UnicodeError, RecursionError) as exc:
            raise ValueError(f"{name}: cannot parse YAML") from exc
        except ValueError as exc:
            raise ValueError(f"{name}: {exc}") from exc
        report["uses"].extend({"file": name, **row} for row in rows)
        if updated != source:
            patches.append(patch_for(name, source, updated))
    patch = "".join(patches).encode()
    if patch:
        if git(root, "--no-optional-locks", "status", "--porcelain", "--ignored",
               "--untracked-files=all", "--", ".github/workflows"):
            raise ValueError("commit or set aside local workflow changes before updating")
        git(root, "apply", "--check", "--whitespace=nowarn", data=patch)
        report["status"] = "ready"
        report["approval"] = hashlib.sha256(json.dumps(snapshot).encode() + patch).hexdigest()
    elif report["uses"]:
        report["status"] = "current"
    return report, patch


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", help="owner/repo or owner/repo/path")
    parser.add_argument("old")
    parser.add_argument("new")
    parser.add_argument("roots", nargs="+", type=Path)
    parser.add_argument("--approve", metavar="ID")
    args = parser.parse_args()
    if not re.fullmatch(r"[\w.-]+(?:/[\w.-]+)+", args.action, re.ASCII) or any(
            item in (".", "..") for item in args.action.split("/")):
        parser.error("invalid action name")
    if not re.fullmatch(r"[\w./+-]+", args.old, re.ASCII) or args.old == args.new:
        parser.error("supply a distinct literal source revision")
    if not re.fullmatch(r"[a-f0-9]{40}", args.new):
        parser.error("target revision must be a full lowercase commit SHA")
    apply = args.approve is not None
    if apply and len(args.roots) != 1:
        parser.error("approve one checkout at a time")
    results = []
    for directory in args.roots:
        try:
            root = directory.resolve(strict=True)
            report, patch = plan(root, args.action, args.old, args.new)
            if apply:
                if report.get("approval") != args.approve:
                    raise ValueError("missing or stale approval")
                git(root, "apply", "--whitespace=nowarn", data=patch)
                del report["approval"]
                report["status"] = "applied"
        except (ValueError, OSError, RuntimeError, subprocess.CalledProcessError) as exc:
            report = {"repo": str(directory), "status": "blocked", "reason": str(exc)}
        results.append(report)
    print(json.dumps(results, indent=2))
    return int(apply and results[0]["status"] != "applied")


if __name__ == "__main__":
    sys.exit(main())
