"""Reduce one Slack conversation to source-linked daily updates, without network I/O."""

import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


def timestamp(value):
    if not isinstance(value, str) or not re.fullmatch(
        r"(0|[1-9][0-9]{0,10})\.[0-9]{6}", value
    ):
        raise ValueError("Expected a Slack timestamp with six decimal places.")
    return value


def ticks(ts):
    return int(timestamp(ts).replace(".", ""))


def team_time(ts, zone):
    seconds, micros = divmod(ticks(ts), 1_000_000)
    return (
        datetime.fromtimestamp(seconds, UTC)
        .replace(microsecond=micros)
        .astimezone(zone)
    )


def check_day(value):
    if not isinstance(value, str) or date.fromisoformat(value).isoformat() != value:
        raise ValueError("Expected a calendar day.")
    return value


@dataclass(frozen=True)
class Revision:
    ts: str
    version: str
    user: str
    text: str
    thread: str | None


def revision(event):
    """Support plain rows, flat export edits and nested message_changed events."""
    is_edit = event.get("subtype") == "message_changed"
    msg = event.get("message", event) if is_edit else event
    if not isinstance(msg, dict):
        raise TypeError("Invalid edit.")
    if msg.get("bot_id") or msg.get("subtype") not in (
        None,
        "thread_broadcast",
        "message_changed",
        "me_message",
    ):
        if is_edit:
            raise ValueError("Unsupported edit. Provide a text-only export.")
        return None
    if is_edit:
        if (
            "thread_ts" in event
            and msg.get("thread_ts", event["thread_ts"]) != event["thread_ts"]
        ):
            raise ValueError("Contradictory thread metadata.")
        ts = timestamp(event.get("original_ts") if msg is event else msg.get("ts"))
        if event.get("original_ts", ts) != ts:
            raise ValueError("Conflicting message timestamps.")
    else:
        if msg.get("hidden"):
            return None
        ts = timestamp(msg.get("ts"))
    edited = msg.get("edited", {})
    if not isinstance(edited, dict):
        raise TypeError("Invalid edit timestamp.")
    version = timestamp(edited.get("ts", event.get("ts")))
    if ticks(version) < ticks(ts):
        raise ValueError("Edit predates message.")
    user, text = msg.get("user"), msg.get("text")
    if not isinstance(user, str) or not re.fullmatch(r"[UW][A-Z0-9]{1,40}", user):
        raise ValueError("Expected a Slack member ID.")
    if not isinstance(text, str) or len(text) > 40000:
        raise ValueError("Expected message text.")
    text.encode("utf-8")
    thread = msg.get("thread_ts", event.get("thread_ts"))
    if thread is not None and ticks(thread) > ticks(ts):
        raise ValueError("Reply predates parent.")
    return Revision(ts, version, user, text, thread)


def snapshot(events):
    """Resolve history before filtering. Deleted text must never reappear on an earlier day."""
    if not isinstance(events, list) or len(events) > 20000:
        raise ValueError("Supply at most 20000 records from one channel.")
    deleted = set()
    messages = defaultdict(list)
    channels = set()
    for event in events:
        if not isinstance(event, dict):
            raise TypeError("Invalid record.")
        if event.get("type") != "message":
            continue
        for source in (event, event.get("message"), event.get("previous_message")):
            if isinstance(source, dict) and "channel" in source:
                channel = source["channel"]
                if not isinstance(channel, str) or not channel.strip():
                    raise ValueError("Invalid channel.")
                channels.add(channel)
                if len(channels) > 1:
                    raise ValueError("Mixed channels.")
        if event.get("subtype") == "message_deleted":
            ts = timestamp(event.get("deleted_ts", event.get("original_ts")))
            if event.get("original_ts", ts) != ts:
                raise ValueError("Conflicting deletion targets.")
            deleted.add(ts)
            continue
        row = revision(event)
        if row is not None:
            messages[row.ts].append(row)
    for ts in sorted(messages.keys() - deleted, key=ticks):
        rows = messages[ts]
        latest = max(rows, key=lambda r: ticks(r.version))
        threads = {r.thread for r in rows if r.thread is not None}
        if len(threads) > 1 or any(
            r.user != latest.user
            or (r.version == latest.version and r.text != latest.text)
            for r in rows
        ):
            raise ValueError("Conflicting revisions.")
        yield latest, next(iter(threads), None)


LABELS = {
    "done": "done",
    "yesterday": "done",
    "completed": "done",
    "next": "next",
    "today": "next",
    "plan": "next",
    "blocked": "blocked",
    "blocker": "blocked",
    "blockers": "blocked",
    "昨天": "done",
    "已完成": "done",
    "今天": "next",
    "计划": "next",
    "阻塞": "blocked",
    "阻碍": "blocked",
}
EMPTY = {"none", "no", "nothing", "no blockers", "无", "没有"}
FIELDS = ("done", "next", "blocked", "no_blockers", "review")


def lines(text):
    """Only an explicit heading can label a bullet list. Stop at a blank or stray line."""
    section = None
    fenced = False
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line:
            section = None
            continue
        if fenced or "```" in line:
            if line.count("```") % 2:
                fenced = not fenced
            section = None
            yield number, "review", line
            continue
        bullet = re.match(r"^[-*•]\s+", line)
        content = line[bullet.end() :] if bullet else line
        match = re.match(r"^([^:：]{1,28})[:：](.*)$", content)
        if match and (field := LABELS.get(match[1].strip(" *").casefold())):
            value = match[2].strip()
            if content.startswith("*") and match[1].count("*") == 1:
                value = value.removeprefix("*").strip()
            section = field if not value else None
            if not value:
                continue
        elif section and bullet and content:
            field, value = section, content
        else:
            section = None
            yield number, "review", line
            continue
        if field == "blocked" and value.casefold().strip("*_.!。 ") in EMPTY:
            field = "no_blockers"
        yield number, field, value


def build(events, timezone_name, thread=None):
    """Compute daily groups once. Requests can only select an already indexed day."""
    try:
        zone = ZoneInfo(timezone_name)
    except ZoneInfoNotFoundError:
        raise ValueError("Unknown time zone.") from None
    if thread is not None:
        timestamp(thread)
    days = {}
    items = 0
    for row, root in snapshot(events):
        if thread is not None and (root != thread or row.ts == thread):
            continue
        dt = team_time(row.ts, zone)
        day = dt.date().isoformat()
        for number, field, value in lines(row.text):
            items += 1
            if items > 20000:
                raise ValueError("Select a smaller export.")
            users = days.setdefault(day, {})
            if row.user not in users:
                users[row.user] = {"user": row.user, **{key: [] for key in FIELDS}}
            users[row.user][field].append(
                {
                    "text": value,
                    "ts": row.ts,
                    "line": number,
                    "local": dt.isoformat(),
                    "thread_ts": root,
                    "edited": row.version != row.ts,
                }
            )
    return days


def report(days, day, timezone_name, thread=None):
    users = days.get(check_day(day), {})
    people = [users[user] for user in sorted(users)]
    return {
        "day": day,
        "timezone": timezone_name,
        "thread_ts": thread,
        "counts": {k: sum(len(p[k]) for p in people) for k in FIELDS},
        "people": people,
    }
