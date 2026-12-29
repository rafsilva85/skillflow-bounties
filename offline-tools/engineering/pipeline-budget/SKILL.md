---
name: pipeline-budget
description: Estimate which CI job would save the most wall time if halved. Pass observed seconds and explicit needs dependencies. Use a representative successful run with all dependencies present.
---

# Prioritize CI speedups

## Overview

Estimate which CI job would save the most wall time if halved. Pass observed seconds and explicit needs dependencies. Use a representative successful run with all dependencies present.

## Usage

In a Manus workspace with Python 3.11 and the repository dependencies installed, place a single input object in input.json. Run python run.py analyze < input.json from the offline-tools directory. Capture the JSON result before proposing edits. The command reads standard input only and writes the result to standard output.

The estimate assumes unlimited workers and zero queue delay. Compare equivalent workflows. A tied critical path may show zero gain for either individual change. In that case model a combined change and compare the new baseline. Confirm gains with actual runs before changing infrastructure.

## Examples

Each sample is a separate request. The expected value is shown for one field in the response. Run the tests from the offline-tools directory with `python -m pytest -q` to exercise all three examples. Use synthetic records until you have confirmed the result shape and checked the input for private information.

```json
{
  "jobs": {
    "build": {
      "seconds": 4
    },
    "test": {
      "seconds": 8,
      "needs": [
        "build"
      ]
    },
    "lint": {
      "seconds": 8
    }
  }
}
```

Expected `wall_seconds` → `12`.

```json
{
  "jobs": {
    "build": {
      "seconds": 4
    },
    "test": {
      "seconds": 4,
      "needs": [
        "build"
      ]
    },
    "lint": {
      "seconds": 8
    }
  }
}
```

Expected `prioritize` → `[]`.

```json
{
  "jobs": {
    "build": {
      "seconds": 4
    },
    "test": {
      "seconds": 12,
      "needs": [
        "build"
      ]
    },
    "lint": {
      "seconds": 8
    }
  }
}
```

Expected `saving_if_halved.test` → `6`.
