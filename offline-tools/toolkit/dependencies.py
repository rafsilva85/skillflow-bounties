"""Plan an atomic batch of exact pin changes from requirements.txt snapshots."""

import re

from packaging.utils import canonicalize_name
from packaging.version import Version


def update(files: dict[str, str], package: str, current: str, target: str) -> dict:
    """Rewrite exact Python pins, returning previews only if every repo agrees."""
    name = canonicalize_name(package, validate=True)
    if str(Version(target)) != target or Version(target) <= Version(current):
        raise ValueError("Supply a higher canonical version")
    changed, blocked = {}, []
    for repo, content in files.items():
        lines = content.splitlines(keepends=True)
        for i, line in enumerate(lines):
            m = re.match(r"^\s*([\w.-]+)(?:\[[^\]]+\])?", line)
            if not m or canonicalize_name(m[1]) != name:
                continue
            pin = re.fullmatch(
                r"(\s*==\s*)([^\s;#]+)(\s*(?:#.*)?)", line[m.end() :], re.S
            )
            if (
                not pin
                or pin[2] != current
                or "--hash" in line
                or line.rstrip().endswith(chr(92))
            ):
                blocked.append({"repo": repo, "line": i + 1})
                continue
            lines[i] = line[: m.end()] + pin[1] + target + pin[3]
        if "".join(lines) != content:
            changed[repo] = "".join(lines)
    return {"blocked": blocked, "files": {} if blocked else changed}
