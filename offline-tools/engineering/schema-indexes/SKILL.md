---
name: schema-indexes
description: Review table metadata for missing foreign key index prefixes and possible redundant indexes. Include only plain, full B-tree indexes and supply column lists in actual key order.
---

# Analyze database indexes

## Overview

Review table metadata for missing foreign key index prefixes and possible redundant indexes. Include only plain, full B-tree indexes and supply column lists in actual key order.

## Usage

For local checks run python -m uvicorn actions:app on loopback. POST JSON to /schema. The adjacent openapi.json describes the GPT Action. Before importing, replace the example host with your approved HTTPS endpoint behind authentication. The local demonstration has no authentication and should stay on loopback. You can also test with a local client such as a Claude Code shell.

For equality filters, all foreign key columns must occupy the leading positions in any order. An index prefix overlap is a review hint. Check collation, uniqueness, predicates and query plans before drawing conclusions. This action generates no DDL and needs no database credentials.

## Examples

Each sample is a separate request. The expected value is shown for one field in the response. Run the tests from the offline-tools directory with `python -m pytest -q` to exercise all three examples. Use synthetic records until you have confirmed the result shape and checked the input for private information.

```json
[
  {
    "name": "orders",
    "foreign_keys": [
      [
        "customer"
      ]
    ],
    "indexes": [
      [
        "customer",
        "date"
      ]
    ]
  }
]
```

Expected `findings` → `[]`.

```json
[
  {
    "name": "orders",
    "foreign_keys": [
      [
        "customer"
      ]
    ],
    "indexes": [
      [
        "date",
        "customer"
      ]
    ]
  }
]
```

Expected `findings.0.kind` → `"uncovered_fk"`.

```json
[
  {
    "name": "orders",
    "foreign_keys": [
      [
        "id"
      ]
    ],
    "indexes": [
      [
        "id"
      ],
      [
        "id",
        "date"
      ]
    ]
  }
]
```

Expected `findings.0.kind` → `"review_prefix"`.
