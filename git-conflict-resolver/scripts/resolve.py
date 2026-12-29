"""Produce a reviewed candidate from an unmerged index path or three notebooks."""
import argparse
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory

MAX_BYTES = 16 * 1024 * 1024
SIDES = ("base", "ours", "theirs")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def read_file(path):
    require(not path.is_symlink() and path.is_file(), "Expected a regular file")
    with path.open("rb") as stream:
        data = stream.read(MAX_BYTES + 1)
    require(len(data) <= MAX_BYTES, "Snapshot exceeds 16 MiB")
    return data


def git_env():
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.update(GIT_NO_LAZY_FETCH="1", GIT_TERMINAL_PROMPT="0",
               GIT_ALLOW_PROTOCOL="", GIT_NO_REPLACE_OBJECTS="1")
    return env


def read_index(root, name):
    """Restrict Git to the requested root and a literal path. Never check out a blob."""
    require(root.is_dir(), "Expected a working tree root")
    require(name and "\\" not in name and not re.match("^[a-zA-Z]:", name)
            and not any(p in ("", ".", "..") for p in name.split("/")),
            "Use a repository-relative path with forward slashes")
    env = git_env()

    def git(*args):
        result = subprocess.run(
            ["git", "--no-optional-locks", "--literal-pathspecs", "-c",
             "core.fsmonitor=false", *args], cwd=root, env=env, timeout=20,
            stdin=subprocess.DEVNULL, capture_output=True)
        require(not result.returncode, "Git could not read the local index or blob")
        return result.stdout

    require(git("rev-parse", "--show-prefix") == b"\n", "Use the working tree root")
    entries = git("ls-files", "--unmerged", "-z", "--", name)
    stages = [None] * 3
    for line in entries.split(b"\0"):
        if not line:
            continue
        header, path = line.split(b"\t", 1)
        mode, oid, stage = header.decode("ascii").split()
        require(path == name.encode("utf-8"), "Expected a single exact UTF-8 path")
        require(mode in ("100644", "100755"), "Symlinks and submodules need manual review")
        require(stage in ("1", "2", "3") and re.fullmatch("[a-f0-9]{40,64}", oid),
                "Unexpected Git stage")
        require(int(git("cat-file", "-s", oid)) <= MAX_BYTES, "Blob exceeds 16 MiB")
        stages[int(stage) - 1] = (mode, git("cat-file", "blob", oid))
    require(sum(x is not None for x in stages) >= 2, "No supported unmerged stages at this path")
    return stages


def unique_keys(items):
    obj = dict(items)
    require(len(obj) == len(items), "Duplicate notebook JSON key")
    return obj


def notebook(raw):
    doc = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_keys)
    # Reject non-finite values and unpaired surrogates before comparing JSON.
    json.dumps(doc, ensure_ascii=False, allow_nan=False).encode("utf-8")
    require(isinstance(doc, dict) and set(doc) == {"cells", "metadata", "nbformat", "nbformat_minor"}
            and type(doc["nbformat"]) is int and doc["nbformat"] == 4
            and type(doc["nbformat_minor"]) is int and doc["nbformat_minor"] == 5
            and isinstance(doc["metadata"], dict) and isinstance(doc["cells"], list),
            "Expected an nbformat 4.5 notebook with stable cell IDs")
    doc["metadata"].pop("widgets", None)
    cells = {}
    for cell in doc["cells"]:
        require(isinstance(cell, dict), "Invalid cell")
        key, kind = cell.get("id"), cell.get("cell_type")
        require(isinstance(key, str) and re.fullmatch("[a-zA-Z0-9_-]{1,64}", key)
                and key not in cells, "Missing, invalid or duplicate cell ID")
        require(kind in ("code", "markdown", "raw") and isinstance(cell.get("metadata"), dict),
                "Invalid cell type or metadata")
        src = cell.get("source")
        if isinstance(src, list) and all(isinstance(s, str) for s in src):
            cell["source"] = "".join(src)
        else:
            require(isinstance(src, str), "Invalid cell source")
        fields = {"id", "cell_type", "metadata", "source"}
        if kind == "code":
            require(isinstance(cell.get("outputs"), list) and "execution_count" in cell,
                    "Expected code cell outputs and execution_count")
            fields.update(("outputs", "execution_count"))
            cell.update(outputs=[], execution_count=None)
            cell["metadata"].pop("execution", None)
        else:
            fields.add("attachments")
            require(isinstance(cell.get("attachments", {}), dict), "Invalid attachments")
        require(set(cell) <= fields, "Unsupported cell field")
        cells[key] = cell
    return doc["metadata"], cells


def infer_order(orders, keys):
    """Accept a one-sided change, an identical change, or a unique common ordering."""
    base, ours, theirs = orders
    for candidate, other in ((ours, theirs), (theirs, ours)):
        if len(candidate) == len(keys) and (candidate == other or other == base):
            return candidate
    # Edges from each side retain insertion anchors. Never break a tie by ID.
    edges = {k: set() for k in keys}
    degree = dict.fromkeys(keys, 0)
    for order in (ours, theirs):
        for before, after in zip(order, order[1:]):
            if after not in edges[before]:
                edges[before].add(after)
                degree[after] += 1
    ready = [k for k in keys if degree[k] == 0]
    merged = []
    while len(ready) == 1:
        key = ready.pop()
        merged.append(key)
        for after in edges[key]:
            degree[after] -= 1
            if degree[after] == 0:
                ready.append(after)
    return merged if len(merged) == len(keys) else None


class Review:
    def __init__(self, picks, preview=False):
        self.picks = {}
        for item in picks:
            key, sep, side = item.partition("=")
            require(sep and side in ("ours", "theirs") and key not in self.picks,
                    "Each --pick must be KEY=ours or KEY=theirs, once per key")
            self.picks[key] = side
        self.report = {"decisions": {}, "needed": []}
        self.preview = preview

    def choose(self, key, values, describe=lambda v: v, force=False):
        base, ours, theirs = map(canonical, values)
        if not force:
            if ours == theirs or base == theirs:
                return values[1]
            if base == ours:
                return values[2]
        selected = self.picks.pop(key, None)
        self.report["decisions"][key] = {
            "versions": {s: describe(v) for s, v in zip(SIDES, values)},
            "selected": selected,
        }
        if selected is None:
            self.report["needed"].append(key)
            # Only for a provisional plan. Unresolved plans cannot be rendered.
            return values[1] if values[1] is not None else values[2]
        return values[SIDES.index(selected)]

    def cell_info(self, cell):
        if cell is None:
            return None
        info = {"type": cell["cell_type"], "length": len(cell["source"]),
                "sha256": digest(canonical(cell).encode())}
        if self.preview:
            info["source_start"] = cell["source"][:240]
        return info

    def merge_notebooks(self, stages, order):
        docs = [notebook(s[1]) if s else (None, {}) for s in stages]
        meta = self.choose("metadata", [m for m, _ in docs],
                           lambda m: None if m is None else digest(canonical(m).encode()))
        maps = [cells for _, cells in docs]
        kept = {}
        for key in sorted(set().union(*maps)):
            cell = self.choose("cell." + key, [m.get(key) for m in maps], self.cell_info)
            if cell is not None:
                kept[key] = cell
        orders = [[k for k in m if k in kept] for m in maps]
        sequence = infer_order(orders, kept)
        if sequence is None:
            self.report["orders"] = dict(zip(SIDES, orders))
            if order is None:
                self.report["needed"].append("--order")
                return None
            sequence = order.split(",")
            require(len(sequence) == len(kept) and set(sequence) == set(kept),
                    "Supply every retained cell ID exactly once in --order")
        else:
            require(order is None, "An explicit order is unnecessary")
        self.report["cell_order"] = sequence
        doc = {"nbformat": 4, "nbformat_minor": 5, "metadata": meta,
               "cells": [kept[k] for k in sequence]}
        return encode_notebook(doc)


def encode_notebook(doc):
    return (json.dumps(doc, indent=1, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")

def describe(stage):
    if stage is None:
        return None
    return {"mode": stage[0], "bytes": len(stage[1]), "sha256": digest(stage[1])}


def merge_hunks(stages, review):
    """Combine Git's clean edits, requiring one explicit pick per diff3 conflict."""
    endings = set()
    with TemporaryDirectory() as tmp:
        for side, (_, data) in zip(SIDES, stages):
            data.decode("utf-8")
            require(b"\0" not in data and (not data or data.endswith(b"\n")),
                    "Hunk mode needs UTF-8 text with final newlines")
            require(not re.search(rb"(?m)^(?:<{7}|\|{7}|={7}|>{7})", data),
                    "Existing marker-like lines need whole-file review")
            if data:
                crlf = data.count(b"\r\n")
                require(crlf == data.count(b"\r") and crlf in (0, data.count(b"\n")),
                        "Mixed line endings need whole-file review")
                endings.add(bool(crlf))
            (Path(tmp) / side).write_bytes(data)
        require(len(endings) <= 1, "Different line endings need whole-file review")
        proc = subprocess.run(
            ["git", "merge-file", "-p", "--diff3", "-L", "ours", "-L", "base", "-L", "theirs",
             "ours", "base", "theirs"], cwd=tmp, env=git_env(), capture_output=True,
            stdin=subprocess.DEVNULL, timeout=20)
    require(0 <= proc.returncode <= 127, "Git could not merge these files")
    stream = BytesIO(proc.stdout)
    markers = (b"<<<<<<< ours", b"||||||| base", b"=======", b">>>>>>> theirs")

    def section(end):
        part = bytearray()
        for line in stream:
            token = line.rstrip(b"\r\n")
            if token == end:
                return bytes(part)
            require(token not in markers, "Unexpected merge marker")
            part.extend(line)
        raise ValueError("Incomplete diff3 output")

    def describe_part(part):
        info = {"bytes": len(part), "sha256": digest(part)}
        if review.preview:
            info["start"] = part.decode("utf-8")[:240]
        return info

    out = bytearray()
    count = 0
    for line in stream:
        token = line.rstrip(b"\r\n")
        if token == markers[0]:
            ours, base, theirs = (section(m) for m in markers[1:])
            count += 1
            parts = [base, ours, theirs]
            summaries = list(map(describe_part, parts))
            selected = review.choose(f"hunk.{count}", summaries, force=True)
            out.extend(parts[summaries.index(selected)])
        else:
            require(token not in markers, "Unexpected diff3 marker")
            out.extend(line)
    require(proc.returncode == min(count, 127), "Unexpected conflict count")
    return bytes(out)


def propose(stages, is_notebook, review, order, hunks):
    if hunks:
        require(all(stages) and not is_notebook and order is None,
                "Hunk mode requires three ordinary text stages")
        return review.choose("mode", [s[0] for s in stages]), merge_hunks(stages, review)
    if is_notebook:
        review.report["clears"] = ["outputs", "execution_count", "metadata.execution",
                                   "notebook.metadata.widgets"]
    if is_notebook and all(stages):
        mode = review.choose("mode", [s[0] for s in stages])
        return mode, review.merge_notebooks(stages, order)

    require(order is None, "Cell order only applies to three notebooks")
    # Add/add and modify/delete must keep mode and contents together.
    refs = list(map(describe, stages))
    if not all(stages):
        chosen = review.choose("file", refs, force=True)
        if chosen is None:
            return None, None
        mode, data = stages[refs.index(chosen)]
        if is_notebook:
            metadata, cells = notebook(data)
            data = encode_notebook({"nbformat": 4, "nbformat_minor": 5,
                                    "metadata": metadata, "cells": list(cells.values())})
        return mode, data

    mode = review.choose("mode", [s[0] for s in stages])
    selected = review.choose("content", [r["sha256"] for r in refs])
    return mode, next(s[1] for s, r in zip(stages, refs) if r["sha256"] == selected)


def inputs(args):
    if args.repo:
        require(args.path, "Supply --path with --repo")
        root = Path(args.repo).resolve(strict=True)
        return root, args.path, read_index(root, args.path)
    require(args.path is None, "--path requires --repo")
    paths = [Path(p) for p in args.snapshots]
    return None, paths[0].name, [("100644", read_file(p)) for p in paths]


def save(path, data, root):
    require(path, "Supply --out with a new candidate filename")
    target = Path(path)
    parent = target.parent.resolve(strict=True)
    require(root is None or not parent.is_relative_to(root), "Choose an output outside the working tree")
    require(not target.is_symlink(), "Output cannot be a symlink")
    with target.open("xb") as stream:
        stream.write(data)


def run(args):
    root, name, stages = inputs(args)
    is_notebook = root is None or name.lower().endswith(".ipynb")
    review = Review(args.pick, args.preview)
    report = review.report
    report.update(path=name, kind="notebook" if is_notebook else "file",
                  stages=dict(zip(SIDES, map(describe, stages))))
    if args.hunks:
        report["kind"] = "hunks"
    identity = [1, str(root) if root else args.snapshots, name, report["kind"], report["stages"]]
    report["review"] = digest(canonical(identity).encode())
    if args.action == "render":
        require(args.review == report["review"], "Missing or stale --review. Plan again")
    else:
        require(args.out is None and args.review is None, "--out and --review are for render only")
    mode, data = propose(stages, is_notebook, review, args.order, args.hunks)
    require(not review.picks, "Unknown or unnecessary --pick. Check the current plan")
    report["mode"] = mode
    if report["needed"]:
        require(args.action == "plan", "Unresolved choices. Re-run plan with --pick or --order")
        report["result"] = "needs review"
    elif mode is None:
        require(args.out is None, "Deletion is a recommendation only. Omit --out")
        report["result"] = "recommend deletion only"
    else:
        report["candidate_sha256"] = digest(data)
        report["result"] = "ready"
        if args.action == "render":
            save(args.out, data, root)
            report["result"] = "wrote candidate"
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("action", choices=("plan", "render"))
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--repo", help="working tree root")
    source.add_argument("--snapshots", nargs=3, metavar=("BASE", "OURS", "THEIRS"),
                        help="three exported notebook files in this exact order")
    parser.add_argument("--path", help="literal repository-relative path")
    parser.add_argument("--preview", action="store_true", help="show up to 240 characters per cell or hunk")
    parser.add_argument("--hunks", action="store_true", help="merge regular text one conflict at a time")
    parser.add_argument("--pick", action="append", default=[], metavar="KEY=SIDE")
    parser.add_argument("--order", help="comma-separated cell IDs for ambiguous order")
    parser.add_argument("--review", help="review token from plan")
    parser.add_argument("--out", help="new candidate path outside the target repository")
    try:
        print(json.dumps(run(parser.parse_args()), indent=2, sort_keys=True))
    except (ValueError, OSError, RecursionError, subprocess.SubprocessError) as error:
        print("Cannot resolve: " + ascii(str(error)), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
