---
name: review-routing
description: Review a GitHub pull request file list for identity, release workflow and dependency changes. Use previous_filename on moves so removing a file from a sensitive directory still requests the relevant team.
---

# Review pull request ownership

## Overview

Review a GitHub pull request file list for identity, release workflow and dependency changes. Use previous_filename on moves so removing a file from a sensitive directory still requests the relevant team.

## Usage

For local checks run python -m uvicorn actions:app on loopback. POST JSON to /review. The adjacent openapi.json describes the GPT Action. Before importing, replace the example host with your approved HTTPS endpoint behind authentication. The local demonstration has no authentication and should stay on loopback. You can also test with a local client such as a Claude Code shell.

Use approvals for the current commit only. Verify identities in the hosting platform. This path-based security review checks routing and cannot attest implementation correctness. List every missing review team and the files that require it.

## Examples

Each sample is a separate request. The expected value is shown for one field in the response. Run the tests from the offline-tools directory with `python -m pytest -q` to exercise all three examples. Use synthetic records until you have confirmed the result shape and checked the input for private information.

```json
{
  "files": [
    {
      "filename": "auth/login.py"
    }
  ]
}
```

Expected `missing_review` → `["identity"]`.

```json
{
  "files": [
    {
      "filename": "archive/a",
      "previous_filename": ".github/workflows/run.yml"
    }
  ]
}
```

Expected `missing_review` → `["release"]`.

```json
{
  "files": [
    {
      "filename": "go.sum"
    }
  ],
  "approved_teams": [
    "dependencies"
  ]
}
```

Expected `missing_review` → `[]`.
