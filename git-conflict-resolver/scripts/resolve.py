"""Resolve one three-stage Git conflict to stdout. No worktree or index writes."""

import argparse
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile


LIMIT = 1024 * 1024
MISSING = object()
SIDES = ("base", "stage2", "stage3")
LOCKFILES = {"package-lock.json", "npm-shrinkwrap.json", "pnpm-lock.yaml",
             "composer.lock", "yarn.lock", "bun.lockb", "deno.lock"}


def require(ok, message):
    if not ok:
        raise ValueError(message)


@dataclass(frozen=True)
class Number:
    # Preserve the original token. In particular, True == 1 in Python and
    # round-tripping a long decimal via float can silently change its value.
    token: str


def unique(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "duplicate JSON key")
        result[key] = value
    return result


def invalid_constant(token):
    raise ValueError("non-finite JSON number")


def parse(text):
    return json.loads(text, object_pairs_hook=unique, parse_float=Number,
                      parse_int=Number, parse_constant=invalid_constant)


def encode(value):
    """Serialize valid JSON, including exact numeric tokens from the parser."""
    if isinstance(value, Number):
        return value.token
    if isinstance(value, dict):
        return "{" + ", ".join(json.dumps(k) + ": " + encode(v)
                               for k, v in value.items()) + "}"
    if isinstance(value, list):
        return "[" + ", ".join(map(encode, value)) + "]"
    return json.dumps(value, allow_nan=False)


def merge_json(base, left, right, choose, pointer=""):
    if left == right or right == base:
        return left
    if left == base:
        return right
    if all(isinstance(x, dict) for x in (base, left, right)):
        result = {}
        for key in dict.fromkeys([*left, *right, *base]):
            child = pointer + "/" + key.replace("~", "~0").replace("/", "~1")
            value = merge_json(base.get(key, MISSING), left.get(key, MISSING),
                               right.get(key, MISSING), choose, child)
            if value is not MISSING:
                result[key] = value
        return result
    # Different additions at the same key, delete/edit, arrays and type
    # changes all need explicit decisions. A missing key differs from null.
    return choose(pointer, (base, left, right))


def git(root, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_TERMINAL_PROMPT="0", GIT_NO_LAZY_FETCH="1",
               GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
    return subprocess.run(
        ["git", "--no-optional-locks", "--literal-pathspecs", "--no-replace-objects",
         "-c", "core.fsmonitor=false", "-C", str(root), *args],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=15, env=env,
        stdin=subprocess.DEVNULL, check=False)


def read_git(root, *args):
    proc = git(root, *args)
    require(proc.returncode == 0, "Git could not read the repository or local blobs")
    return proc.stdout


def index(root, path):
    require(not any(part in ("", ".", "..") for part in path.split("/")),
            "use a repository-relative file path")
    require(Path(path).name.lower() not in LOCKFILES and not path.lower().endswith(".lock"),
            "regenerate lockfiles with their package manager")
    require(read_git(root, "rev-parse", "--show-prefix") == b"\n",
            "--repo must be the worktree root")
    entries = {}
    data = read_git(root, "ls-files", "--unmerged", "-z", "--", path)
    for record in data.split(b"\0"):
        if not record:
            continue
        meta, filename = record.split(b"\t", 1)
        require(filename == os.fsencode(path), "expected exactly one literal file")
        mode, oid, stage = meta.decode("ascii").split()
        require(mode in ("100644", "100755"), "only regular files are supported")
        entries[stage] = {"mode": mode, "oid": oid}
    require(set(entries) == {"1", "2", "3"}, "need one base and both side stages")
    require(len({e["mode"] for e in entries.values()}) == 1, "file mode conflict")
    return {"path": path, "stages": entries}


def blob(root, oid):
    require(int(read_git(root, "cat-file", "-s", oid)) <= LIMIT, "stage exceeds 1 MiB")
    raw = read_git(root, "cat-file", "blob", oid)
    require(b"\0" not in raw, "binary input")
    return raw.decode("utf-8")


def merge_text(versions, choose):
    for text in versions:
        require("\r" not in text and (not text or text.endswith("\n")),
                "text stages must use LF and end with a newline")
        require(not re.search(r"^(?:<{7}|={7}|>{7}|\|{7})", text, re.M),
                "stage already contains a possible conflict marker")
    with tempfile.TemporaryDirectory() as folder:
        for name, text in zip(SIDES, versions):
            (Path(folder) / name).write_bytes(text.encode("utf-8"))
        proc = git(folder, "merge-file", "-p", "--diff3", "-L", "stage2",
                   "-L", "base", "-L", "stage3", "stage2", "base", "stage3")
    require(0 <= proc.returncode <= 127, "git merge-file failed")
    merged = proc.stdout.decode("utf-8")
    start, mid, split, end = ("<<<<<<< stage2\n", "||||||| base\n",
                              "=======\n", ">>>>>>> stage3\n")
    parts = []
    count = 0
    in_hunk = False
    for line in (s + "\n" for s in merged.split("\n")[:-1]):
        if not in_hunk:
            if line == start:
                in_hunk = True
                sections = [[], [], []]
                side = 1
            else:
                parts.append(line)
        elif line == mid and side == 1:
            side = 0
        elif line == split and side == 0:
            side = 2
        elif line == end and side == 2:
            count += 1
            selection = choose(f"hunk:{count}", tuple("".join(v) for v in sections))
            if selection is not MISSING:
                parts.append(selection)
            in_hunk = False
        else:
            sections[side].append(line)
    require(not in_hunk and min(count, 127) == proc.returncode and
            (not merged or merged.endswith("\n")), "unexpected merge-file output")
    return "".join(parts)


def resolve(root, path, review=None):
    snapshot = index(root, path)
    if review is not None:
        require(isinstance(review, dict) and set(review) == {"snapshot", "choices"}
                and review["snapshot"] == snapshot, "stale or invalid review")
        choices = review["choices"]
        require(isinstance(choices, dict) and all(v in SIDES for v in choices.values()),
                "fill every choice with base, stage2 or stage3")
    else:
        choices = {}

    decisions = {}
    conflicts = []

    def choose(key, alternatives):
        decisions[key] = choices.get(key)
        if key in choices:
            return alternatives[SIDES.index(choices[key])]
        item = {"id": key}
        for side, value in zip(SIDES, alternatives):
            item[side] = ({"present": False} if value is MISSING else
                          {"present": True, "value": value})
        conflicts.append(item)
        return MISSING

    versions = [blob(root, snapshot["stages"][str(i)]["oid"]) for i in (1, 2, 3)]
    structured = path.lower().endswith(".json")
    if structured:
        candidate = merge_json(*(parse(v) for v in versions), choose)
    else:
        candidate = merge_text(versions, choose)
    require(review is None or choices.keys() == decisions.keys(),
            "review must cover exactly the current conflicts")
    require(index(root, path) == snapshot, "index changed during analysis")
    report = {"status": "needs_review" if conflicts else "resolved",
              "format": "json" if structured else "text",
              "review": {"snapshot": snapshot, "choices": decisions},
              "conflicts": conflicts}
    if not conflicts:
        report["candidate"] = candidate
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", help="single literal repository-relative path")
    parser.add_argument("--repo", default=".", type=Path, help="worktree root")
    parser.add_argument("--review", type=Path, help="completed review object from the report")
    parser.add_argument("--emit", action="store_true", help="write only a resolved candidate")
    args = parser.parse_args()
    try:
        review = None
        if args.review is not None:
            with args.review.open("rb") as file:
                raw = file.read(LIMIT + 1)
            require(len(raw) <= LIMIT, "review exceeds 1 MiB")
            review = parse(raw.decode("utf-8"))
            require(isinstance(review, dict), "expected a review object")
        report = resolve(args.repo, args.path, review)
        if args.emit:
            if report["conflicts"]:
                print("unresolved choices remaining", file=sys.stderr)
                return 1
            content = report["candidate"]
            if report["format"] == "json":
                content = encode(content) + "\n"
        else:
            content = encode(report) + "\n"
        sys.stdout.buffer.write(content.encode("utf-8"))
        return 1 if report["conflicts"] else 0
    except (ValueError, OSError, subprocess.SubprocessError, RecursionError) as exc:
        print(f"Cannot resolve: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
