---
name: terraform-replacements
description: Inspect resource_changes from Terraform plan JSON. Keep address, previous_address and change.actions only. Provide exact protected addresses. Review replacement order and renamed resources before deployment.
---

# Review Terraform replacements

## Overview

Inspect resource_changes from Terraform plan JSON. Keep address, previous_address and change.actions only. Provide exact protected addresses. Review replacement order and renamed resources before deployment.

## Usage

Configure an MCP client such as Claude Desktop to start the virtual environment Python executable with the absolute path to server.py as its only argument. Use the review_plan tool over stdio. Pass the input object directly. The service accepts exported data and requires no remote account.

Do not forward the plan file or state. Remove attribute values locally, even when marked sensitive. Report both create-before-delete and destroy-before-create replacements. Flag deletion under either the old or new protected name. Check unexpected action sequences manually.

## Examples

Each sample is a separate request. The expected value is shown for one field in the response. Run the tests from the offline-tools directory with `python -m pytest -q` to exercise all three examples. Use synthetic records until you have confirmed the result shape and checked the input for private information.

```json
{
  "resource_changes": [
    {
      "address": "db",
      "change": {
        "actions": [
          "delete",
          "create"
        ]
      }
    }
  ],
  "protected": []
}
```

Expected `replacements.0.destroy_first` → `true`.

```json
{
  "resource_changes": [
    {
      "address": "db",
      "change": {
        "actions": [
          "create",
          "delete"
        ]
      }
    }
  ],
  "protected": [
    "db"
  ]
}
```

Expected `review.0.reason` → `"protected resource deletion"`.

```json
{
  "resource_changes": [
    {
      "address": "db",
      "change": {
        "actions": [
          "update"
        ]
      }
    }
  ],
  "protected": [
    "db"
  ]
}
```

Expected `review` → `[]`.
