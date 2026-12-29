---
name: meeting-actions
description: Turn meeting notes containing Markdown task checkboxes into dated action items. Mark owners with @ handles and specify dates with due YYYY-MM-DD or 期限 followed by the date. Provide an explicit as_of date for repeatable results.
---

# Extract meeting commitments

## Overview

Turn meeting notes containing Markdown task checkboxes into dated action items. Mark owners with @ handles and specify dates with due YYYY-MM-DD or 期限 followed by the date. Provide an explicit as_of date for repeatable results.

## Usage

For local checks run python -m uvicorn actions:app on loopback. POST JSON to /meeting. The adjacent openapi.json describes the GPT Action. Before importing, replace the example host with your approved HTTPS endpoint behind authentication. The local demonstration has no authentication and should stay on loopback. You can also test with a local client such as a Claude Code shell.

Keep the original task and line number for review. Confirm any missing or ambiguous owners or dates. Completed tasks stay visible for context. Plain discussion lines are excluded to avoid inventing commitments. Do not send reminders without authorization.

## Examples

Each sample is a separate request. The expected value is shown for one field in the response. Run the tests from the offline-tools directory with `python -m pytest -q` to exercise all three examples. Use synthetic records until you have confirmed the result shape and checked the input for private information.

```json
{
  "notes": "- [ ] @Kai ship due 2026-02-01",
  "as_of": "2026-02-02"
}
```

Expected `tasks.0.overdue` → `true`.

```json
{
  "notes": "- [x] @Lin ship due 2026-01-01",
  "as_of": "2026-02-02"
}
```

Expected `tasks.0.overdue` → `false`.

```json
{
  "notes": "- [ ] assign reviewer",
  "as_of": "2026-02-02"
}
```

Expected `tasks.0.clarify` → `true`.
