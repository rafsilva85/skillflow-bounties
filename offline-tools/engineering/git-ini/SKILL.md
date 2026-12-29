---
name: git-ini
description: Compare Git base, ours and theirs for a case-sensitive INI file. From the repository root run python /path/to/git_preview.py settings.ini for a read-only preview directly from Git stages 1, 2 and 3.
---

# Resolve INI file conflicts

## Overview

Compare Git base, ours and theirs for a case-sensitive INI file. From the repository root run python /path/to/git_preview.py settings.ini for a read-only preview directly from Git stages 1, 2 and 3.

## Usage

In a Manus workspace with Python 3.11 and the repository dependencies installed, place a single input object in input.json. Run python run.py resolve < input.json from the offline-tools directory. Capture the JSON result before proposing edits. The command reads standard input only and writes the result to standard output.

Review the candidate against both branches. Formatting and comments are not preserved. Reject defaults and empty sections. A delete versus edit conflict yields a section and key with no proposed file. Resolve these with the author. During rebase, check which side is ours. Never stage automatically.

## Examples

Each sample is a separate request. The expected value is shown for one field in the response. Run the tests from the offline-tools directory with `python -m pytest -q` to exercise all three examples. Use synthetic records until you have confirmed the result shape and checked the input for private information.

```json
{
  "base": "[ui]\na=1\nb=1",
  "ours": "[ui]\na=2\nb=1",
  "theirs": "[ui]\na=1\nb=3"
}
```

Expected `merged` → `"[ui]\na = 2\nb = 3\n\n"`.

```json
{
  "base": "[ui]\na=1\nb=1",
  "ours": "[ui]\na=2\nb=1",
  "theirs": "[ui]\na=3\nb=1"
}
```

Expected `merged` → `null`.

```json
{
  "base": "[ui]\na=1\nb=1",
  "ours": "[ui]\nb=1",
  "theirs": "[ui]\na=3\nb=1"
}
```

Expected `conflicts.0.key` → `"a"`.
