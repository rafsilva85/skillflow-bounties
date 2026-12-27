# Resolve a Git conflict with Manus

Give Manus one path from a trusted local checkout with an in-progress merge or rebase. This skill reads the three versions from Git's index and produces a candidate for review. Independent JSON edits can merge even if Git reported a conflict on the same line. For other text, the skill asks Git for a three-way merge and presents the remaining choices by hunk.

## Installation

Import the `git-conflict-resolver` folder, or a ZIP of its contents with `SKILL.md` at the root, in [Manus Skills](https://help.manus.im/en/articles/14753565-how-to-share-and-use-skills-in-manus). Use a workspace with access to the original checkout, Python 3.9+ and recent Git. No Python packages, server, token or model API are required. You can run the CLI directly from this directory.

Only use private fixtures or repositories you can share with the chosen environment. Preview reports include conflicting content and may contain secrets. The helper runs locally and has no upload step.

## Preview and decide

```sh
repo=/path/to/checkout
python3 scripts/resolve.py --repo "$repo" -- settings.json
```

A successful preview exits 0 and includes a candidate. An undecided preview exits 1 and includes a `conflicts` array and a `review` object. Errors such as stale choices exit 2. With `--emit`, only resolved content goes to stdout. Check the exit status even when the output is empty. A resolved empty text file is valid.

Copy just `review` into a private scratch file. Keep the snapshot of path, object IDs and file modes intact. Replace each null in `choices` with one of the following strings.

| Value | Git index | Effect |
| --- | --- | --- |
| `base` | 1 | Restore the common ancestor for this decision |
| `stage2` | 2 | Keep the second stage for this decision |
| `stage3` | 3 | Keep the third stage for this decision |

A normal merge places the current side at stage 2. A rebase can put the user's own replayed commit at stage 3. Confirm with the user when intent is unclear.

```sh
python3 scripts/resolve.py --repo "$repo" --review /private/scratch/review.json --emit -- settings.json
```

Each choice is scoped to one field or hunk. Extra, missing, invalid or stale choices stop the command. The helper checks the index again before returning. Keep the report and selection in the same Git environment. To capture a candidate without truncating an existing file, pass the arguments as a list to Python and create a fresh file only on success.

```python
import subprocess
import sys

args = [sys.executable, "scripts/resolve.py", "--repo", "/path/to/checkout",
        "--review", "/private/scratch/review.json", "--emit", "--", "settings.json"]
candidate = subprocess.run(args, check=True, stdout=subprocess.PIPE).stdout
with open("/private/scratch/new-candidate.json", "xb") as output:
    output.write(candidate)
```

Review the candidate against the original stages **and** the working file. Manual edits made after the conflict only exist in the working file. The helper leaves them in place and never stages the candidate. Validate application-specific invariants and run relevant tests before accepting a change.

## Examples

### 1. Keep two edits on one line

The file `settings.json` starts with `{"locale":"en","timeout":10}`. Stage 2 changes the locale to `fr` and stage 3 changes the timeout to `20`.

```sh
python3 scripts/resolve.py --repo "$repo" --emit -- settings.json
```

The candidate is `{"locale": "fr", "timeout": 20}`. No decision file is needed.

### 2. Distinguish a deletion from a null

For `plans.json`, the base has `{"trial":{"days":7}}`. Stage 2 deletes the field, leaving `{"trial":{}}`. Stage 3 sets the field to null.

```sh
python3 scripts/resolve.py --repo "$repo" -- plans.json
```

The conflict at `/trial/days` has `present: false` on stage 2 and `present: true` with a null value on stage 3. To remove the field, set the review's choices to `{"/trial/days":"stage2"}`. Emit with that review to get `{"trial": {}}`.

### 3. Combine two text decisions

In `notes.txt`, both branches revised the opening line and a separate closing paragraph. The preview reports two hunks separated by unchanged lines. Choose the opening from stage 2 and the closing from stage 3 with `{"hunk:1":"stage2","hunk:2":"stage3"}` in the choices object.

```sh
python3 scripts/resolve.py --repo "$repo" --review /private/scratch/notes-review.json --emit -- notes.txt
```

The result keeps the unchanged middle section and both chosen edits. Hunk numbers refer to this preview only.

## Supported inputs

- One literal, repository-relative path with three regular file stages of the same mode. Each stage and the optional review are limited to 1 MiB. Object data must already be local.
- Strict UTF-8 JSON for `.json` files. Duplicate names and non-finite constants are rejected. Numeric tokens retain their original precision. Output spacing, escaping and key order can change. Arrays are treated as units. Different additions at a previously missing key require a decision.
- JSON decisions use JSON Pointer. The root is the empty string. Escape `~` as `~0` and `/` as `~1` inside a key.
- Other files use UTF-8 text with LF endings and a final newline unless empty. The helper runs `git merge-file --diff3` on temporary copies. It rejects NUL bytes and lines that look like existing conflict markers.
- Handle renames across paths, missing stages, mode changes, symlinks, submodules, generated lockfiles and custom merge drivers separately. The helper blocks common lockfile names and `.lock` suffixes. It does not interpret project-specific filters or validate application semantics.

## Reproduce the tests

```sh
python3 -B -m unittest discover -s tests -v
```

The suite creates disposable Git repositories, performs a real merge and compares index and working file bytes before and after CLI calls. The pure tests include 729 combinations of single-key changes and checks for exact number handling.

MIT under the [bounty repository's license](../README.md#license).
