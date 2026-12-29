"""Preview a merge of the Git index versions of one tracked INI file."""

import difflib
import json
import subprocess
import sys

from toolkit.conflicts import resolve


def preview(path):
    if not path.lower().endswith((".ini", ".cfg")):
        raise ValueError("Expected an INI or CFG path relative to the repository root")

    def git(*args):
        return subprocess.check_output(
            ["git", "--literal-pathspecs", *args], timeout=10
        )

    if git("rev-parse", "--show-prefix").strip():
        raise ValueError("Run at the repository root")

    def snapshot():
        listing = git("ls-files", "-u", "-z", "--", path)
        blobs = {}
        for item in listing.split(b"\0"):
            if not item:
                continue
            info, name = item.split(b"\t", 1)
            mode, oid, stage = info.decode("ascii").split()
            if name.decode("utf-8") != path or mode not in ("100644", "100755"):
                raise ValueError("Expected one regular file")
            blobs[stage] = oid
        if set(blobs) != {"1", "2", "3"}:
            raise ValueError("Expected an unresolved three-stage content conflict")
        return blobs

    blobs = snapshot()
    texts = []
    for stage in ("1", "2", "3"):
        oid = blobs[stage]
        if int(git("cat-file", "-s", oid)) > 1024 * 1024:
            raise ValueError("Stage exceeds one MiB")
        texts.append(git("cat-file", "blob", oid).decode("utf-8-sig"))
    result = resolve(*texts)
    if snapshot() != blobs:
        raise ValueError("Index changed during preview")
    if result["merged"] is not None:
        result["diff"] = "".join(
            difflib.unified_diff(
                texts[1].splitlines(True),
                result["merged"].splitlines(True),
                fromfile="ours",
                tofile="candidate",
            )
        )
    return dict(result, stages=blobs)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Usage: python git_preview.py path/to/config.ini")
    print(json.dumps(preview(sys.argv[1]), indent=2))
