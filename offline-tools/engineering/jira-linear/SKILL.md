---
name: jira-linear
description: Plan a repeat import after a workflow status changes. Use Jira fields.summary and fields.status.name or Linear title and state.name. Pass normalized destination records with id, title, state and external_ref.
---

# Reconcile Jira and Linear

## Overview

Plan a repeat import after a workflow status changes. Use Jira fields.summary and fields.status.name or Linear title and state.name. Pass normalized destination records with id, title, state and external_ref.

## Usage

Configure an MCP client such as Claude Desktop to start the virtual environment Python executable with the absolute path to server.py as its only argument. Use the reconcile tool over stdio. Pass the input object directly. The service accepts exported data and requires no remote account.

Use one source workspace per run. Map source states explicitly. Retain the external reference after every import so reruns can recognize previous work. Resolve any blocked states before importing creates or updates. No network writes are performed.

## Examples

Each sample is a separate request. The expected value is shown for one field in the response. Run the tests from the offline-tools directory with `python -m pytest -q` to exercise all three examples. Use synthetic records until you have confirmed the result shape and checked the input for private information.

```json
{
  "source": "jira",
  "issues": [
    {
      "key": "OPS-7",
      "fields": {
        "summary": "Recount",
        "status": {
          "name": "Ready"
        }
      }
    }
  ],
  "target": [],
  "state_map": {
    "Ready": "Todo"
  }
}
```

Expected `create.0.title` → `"Recount"`.

```json
{
  "source": "jira",
  "issues": [
    {
      "key": "OPS-7",
      "fields": {
        "summary": "Recount",
        "status": {
          "name": "Blocked"
        }
      }
    }
  ],
  "target": [],
  "state_map": {
    "Ready": "Todo"
  }
}
```

Expected `blocked.0.ref` → `"jira:OPS-7"`.

```json
{
  "source": "jira",
  "issues": [
    {
      "key": "OPS-7",
      "fields": {
        "summary": "Recount",
        "status": {
          "name": "Ready"
        }
      }
    }
  ],
  "target": [
    {
      "external_ref": "jira:OPS-7",
      "id": "L1",
      "title": "Old",
      "state": "Todo"
    }
  ],
  "state_map": {
    "Ready": "Todo"
  }
}
```

Expected `update.0.set` → `{"title": "Recount"}`.
