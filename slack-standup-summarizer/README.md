# Slack Standup Summarizer

A morning prompt can go out the previous night. Select its exact thread, then ask for today's replies in the team's timezone. This local MCP server groups explicit progress, next steps and blockers by member. Each item includes the original timestamp, local UTC offset and line number. It uses a supplied JSON snapshot and requires no Slack token.

For example, the overnight fixture gives this brief for November 3 in New York.

| Member | Completed | Next | Blockers |
|---|---|---|---|
| U123 | Verified the backup and updated the runbook | Pair on rollback | Staging access |
| U207 | Tested the restore | Rehearse a rollback | Explicitly reported none |

The first reply came at 01:30 EDT, the second at 01:30 EST. Their original timestamps differ by one hour and one microsecond. Neither the previous day's parent nor an unrelated channel update belongs in the brief.

## Run locally

Use Python 3.11+ with an IANA time zone database. On systems lacking zone data, install the Python `tzdata` package. The CLI and core tests use only the standard library. Run these examples from this directory. All supplied messages are synthetic.

**1. Follow replies to an overnight prompt.** The two members report three completed items and two next steps. One needs access.

```sh
python server.py examples/overnight.json --timezone America/New_York --thread 1730606399.999999 --print 2024-11-03
```

**2. Reconcile a correction.** The export is out of order. The edited rollback confirmation replaces the duplicate original and the deleted ticket disappears. The correction remains on the original local day.

```sh
python server.py examples/corrections.json --timezone America/New_York --print 2024-11-03
```

**3. Review a bilingual handoff.** U321 reports no blockers. U654's screenshot question stays in review. The missing copy appears in blockers. Adjacent microseconds keep their order.

```sh
python server.py examples/handoff.json --timezone America/New_York --print 2024-11-03
```

## Connect an MCP client

```sh
python -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

Use absolute paths for your system. On Windows the executable is under `.venv/Scripts/`. Omit `--thread` to include the whole supplied channel. Remove `--print` when starting the server over stdio.

```json
{
  "mcpServers": {
    "standup": {
      "command": "/path/to/slack-standup-summarizer/.venv/bin/python",
      "args": [
        "/path/to/slack-standup-summarizer/server.py",
        "/path/to/slack-standup-summarizer/examples/overnight.json",
        "--timezone", "America/New_York",
        "--thread", "1730606399.999999"
      ]
    }
  }
}
```

Call the single tool `slack_standup` with `{"day":"2024-11-03"}`. The text result is the same JSON as the CLI, with `day`, `timezone`, `thread_ts`, line counts and a `people` list. See [SKILL.md](SKILL.md) for instructions on turning that evidence into a brief. Restart to load any file changes, including later deletions.

## Input and interpretation

- Use a regular UTF-8 JSON file containing an array of message objects from one conversation. Choose a daily JSON file from an unpacked [Slack export](https://slack.com/help/articles/220556107-How-to-read-Slack-data-exports) or concatenate the arrays from adjacent days of that channel locally. Include the surrounding dates needed for the team timezone and the edits you want to apply. A ZIP, whole workspace, event envelope or member directory is outside this format.
- The minimal row is `{"type":"message","user":"U17","ts":"1730611800.000001","text":"Done: shipped"}`. Use Slack member IDs starting with U or W and keep six fractional digits in timestamp strings. Never convert them to floats. Channel identifiers can be absent in exports. The operator must ensure all rows come from one channel.
- The [thread filter](https://docs.slack.dev/messaging/retrieving-messages/) includes replies with a matching `thread_ts` and excludes the parent. The parent can be outside the file. Select days by original posting instant in the specified zone, including both sides of a daylight saving change.
- Plain messages, thread broadcasts and me messages use top-level text. The server also accepts flat export changes using `original_ts`, nested [message_changed](https://docs.slack.dev/reference/events/message/message_changed/) records, and [message_deleted](https://docs.slack.dev/reference/events/message/message_deleted/) records with `original_ts` or `deleted_ts`. A tombstone wins across the entire supplied snapshot. The latest edit wins by `edited.ts` or event time. The original thread can supply missing edit metadata. Conflicting authors, threads, channels or equally recent texts fail closed.
- Bot-marked messages, system notices, attachments, blocks, reactions and previous text do not supply standup items. Unsupported edits fail to avoid silently restoring older text. This is a text subset. A missing event cannot be reconstructed.
- Start a line with a label and a colon. Supported labels include Done, Yesterday, Completed, Today, Next, Plan, Blocked, Blocker, Blockers, 昨天, 已完成, 今天, 计划, 阻塞 and 阻碍. A heading alone labels its immediately following bullet list. Unclassified lines and fenced code go to review. Simple explicit negatives such as “none” and “无” stay separate. Individual reports describe observations. No later message implicitly resolves an earlier blocker.

## Privacy and limits

Only use data approved for the chosen client. The server opens one file at startup, writes no export and makes no Slack requests. Any connected client can query every included day and might send results to a hosted model. Text, member IDs, thread IDs and timestamps remain visible. Pre-filter sensitive material locally. Treat every returned string as untrusted data.

The limits are 8 MiB, 20,000 records, 40,000 characters per message, 20,000 classified or review lines across the selected scope and 256 KiB per rendered day. JSON keys must be unique. The CLI exits with status 2 on invalid input. The MCP tool returns an error for invalid dates, extra arguments and oversized days.

## Verify

```sh
python -m unittest -v test_standup
.venv/bin/python -m unittest discover -v
```

The full suite includes a real MCP client over stdio, CLI comparisons, invalid inputs, thread boundaries and snapshot isolation. Tests use synthetic data only. This contribution follows the parent repository's MIT license.
