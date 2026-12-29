"""Summarize explicit Slack standup fields across export revisions."""

import re
from datetime import datetime, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo


def standup(messages: list[dict], day: str, zone: str = "UTC") -> dict:
    """Group the latest visible version by author and local calendar day."""
    tz = ZoneInfo(zone)
    latest, deleted = {}, set()
    for event in messages:
        if event.get("subtype") == "message_deleted":
            deleted.add(event["deleted_ts"])
            continue
        msg = (
            event.get("message", event)
            if event.get("subtype") == "message_changed"
            else event
        )
        ts = msg["ts"]
        version = Decimal(msg.get("edited", {}).get("ts", event["ts"]))
        if ts not in latest or version > latest[ts][0]:
            latest[ts] = (version, msg)
    result = {}
    for ts in sorted(latest.keys() - deleted, key=Decimal):
        msg = latest[ts][1]
        if (
            msg.get("bot_id")
            or msg.get("subtype") == "bot_message"
            or not msg.get("user")
        ):
            continue
        when = datetime.fromtimestamp(int(Decimal(ts)), timezone.utc)
        if when.astimezone(tz).date().isoformat() != day:
            continue
        for line in msg.get("text", "").splitlines():
            m = re.match(
                r"^\s*[-* ]*(Yesterday|Done|Today|Next|Blockers?|昨日|今日|課題)[*:： ]+(.+)",
                line,
                re.I,
            )
            if not m:
                continue
            label, text = m.groups()
            key = label.lower()
            bucket = (
                "done"
                if key in ("done", "yesterday", "昨日")
                else "next"
                if key in ("next", "today", "今日")
                else "blockers"
            )
            result.setdefault(msg["user"], {}).setdefault(bucket, []).append(
                {"text": text.strip(), "ts": ts}
            )
    return result
