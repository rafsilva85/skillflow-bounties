---
name: multi-repo-dependency-updater
description: Compare dependency releases across independent repositories and apply only reviewed updates. Use for a direct npm version in package.json and package-lock.json or an active Python pin in requirements.txt, including shared-version decisions, conflicts and repeat runs.
---

# Multi-repo dependency updater

## Overview

Use this Manus skill when a release must work across several checkouts. Keep one decision per project. A batch may contain both a safe change and an incompatible dependency tree.

## Instructions

1. Confirm the ecosystem, dependency, exact candidate versions and allowed project roots. Read the local contribution instructions. Keep npm and Python in separate runs. Do not infer permission to update adjacent projects.
2. Locate the scripts relative to this file. Quote each project path. Plan without `--apply` first. Use `--allow-major` only for an explicitly requested major change.
   - For npm, pass a single `name@version` to `scripts/update.py`. It uses the local npm cache. Add `--online` only with permission to query the public registry.
   - For Python, pass a distribution name to `scripts/python_update.py` with a trusted local `--wheelhouse` and one or more `--candidate` values. Use the intended deployment interpreter. If wheels are missing, report the gap before fetching anything.
3. Show the user which projects can change, which would stay unchanged, which were skipped and what blocked the others. Include additions, removals and indirect version changes from `lock_changes` or `resolved_changes`. For Python, `highest_common` only compares supplied releases under the current interpreter. A null result means there is no verified common choice. Do not silently substitute an older release.
4. A review ID identifies a proposal. Obtain permission for the selected version and repositories before writing. Pass the full `--apply` ID once per approved project. For Python, retain only the chosen candidate. Keep all other inputs fixed. If an approval is stale or a resolver fails, inspect the new plan. Never loosen constraints to force a pass.
5. Read the result even on a nonzero exit. Check each selected diff and re-plan. Expect `unchanged` on updated projects. Report any partial success or manual recovery instructions. Keep reports local unless sharing is requested. These commands do not run project tests, commit or push.

## Examples

Run from the skill directory. The last command demonstrates a selective Python update after the API proposal is approved.

```sh
python3 scripts/update.py ms@2.1.3 ./api "./web app"
python3 scripts/python_update.py trail-map ./api ./worker --wheelhouse ./wheels --candidate 1.9.1 --candidate 1.10.0
python3 scripts/python_update.py trail-map ./api ./worker --wheelhouse ./wheels --candidate 1.9.1 --apply "$api_review_id"
```

## Scope

Use npm 10 or 11 with a v3 lockfile and Python 3.9+, or use Python 3.11+ with pip and packaging for Python pins. Python mode preserves source constraints and edits only the matching version in `requirements.txt`. Read [the README](README.md) for the offline demo, supported inputs, limitations and recovery behavior.
