---
name: slack-standup
description: Build a local-day summary of explicitly labeled Slack updates in one channel. Provide message events, a date and an IANA time zone. Labels include Done, Yesterday, Today, Next, Blocker, 昨日, 今日 and 課題.
---

# Summarize a Slack standup

## Overview

Build a local-day summary of explicitly labeled Slack updates in one channel. Provide message events, a date and an IANA time zone. Labels include Done, Yesterday, Today, Next, Blocker, 昨日, 今日 and 課題.

## Usage

Configure an MCP client such as Claude Desktop to start the virtual environment Python executable with the absolute path to server.py as its only argument. Use the standup tool over stdio. Pass the input object directly. The service accepts exported data and requires no remote account.

ISO dates are evaluated against the original message timestamp. Include edits and deletion events in the export. Report missing participants as unknown. Cite the ts field when summarizing work and keep blockers separate. Unlabeled conversation is ignored.

## Examples

Each sample is a separate request. The expected value is shown for one field in the response. Run the tests from the offline-tools directory with `python -m pytest -q` to exercise all three examples. Use synthetic records until you have confirmed the result shape and checked the input for private information.

```json
{
  "messages": [
    {
      "user": "U1",
      "text": "Done: counts",
      "ts": "0"
    }
  ],
  "day": "1970-01-01"
}
```

Expected `U1.done.0.text` → `"counts"`.

```json
{
  "messages": [
    {
      "user": "U1",
      "text": "今日：再検査",
      "ts": "0"
    }
  ],
  "day": "1970-01-01"
}
```

Expected `U1.next.0.text` → `"再検査"`.

```json
{
  "messages": [
    {
      "user": "U1",
      "text": "Blocker: waiting on PO",
      "ts": "0"
    }
  ],
  "day": "1970-01-01"
}
```

Expected `U1.blockers.0.ts` → `"0"`.
