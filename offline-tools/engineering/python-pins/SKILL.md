---
name: python-pins
description: Prepare synchronized requirements.txt edits across multiple repositories. Provide repo names mapped to file contents, one package and the expected old and new versions.
---

# Update exact Python pins

## Overview

Prepare synchronized requirements.txt edits across multiple repositories. Provide repo names mapped to file contents, one package and the expected old and new versions.

## Usage

In a Manus workspace with Python 3.11 and the repository dependencies installed, place a single input object in input.json. Run python run.py update < input.json from the offline-tools directory. Capture the JSON result before proposing edits. The command reads standard input only and writes the result to standard output.

Use plain direct requirements only. Supply every participating repository and check for missing manifests separately. A divergent pin blocks all previews. Preserve comments and line endings. Review the returned files and rerun each project’s tests before committing. Regenerate hashed lock files with their native tooling.

## Examples

Each sample is a separate request. The expected value is shown for one field in the response. Run the tests from the offline-tools directory with `python -m pytest -q` to exercise all three examples. Use synthetic records until you have confirmed the result shape and checked the input for private information.

```json
{
  "package": "demo_pkg",
  "current": "1.0",
  "target": "1.1",
  "files": {
    "api": "demo-pkg==1.0",
    "jobs": "demo_pkg==1.0 # nightly"
  }
}
```

Expected `files.jobs` → `"demo_pkg==1.1 # nightly"`.

```json
{
  "package": "demo_pkg",
  "current": "1.0",
  "target": "1.1",
  "files": {
    "api": "demo-pkg==1.0",
    "jobs": "demo-pkg==1.2"
  }
}
```

Expected `files` → `{}`.

```json
{
  "package": "demo_pkg",
  "current": "1.0",
  "target": "1.1",
  "files": {
    "api": "demo-pkg==1.0",
    "jobs": "demo-pkg>=1.0"
  }
}
```

Expected `blocked.0.repo` → `"jobs"`.
