"""Convert a bounded subset of English CSV exports into one reviewable batch."""

import csv
import io
import re

KEY = re.compile(r"[A-Z][A-Z0-9_]{0,31}-[1-9][0-9]{0,15}")
UUID = re.compile(r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}")
NUMBER = re.compile(r"[1-9][0-9]{0,17}")
PROJECT = re.compile(r"[A-Z][A-Z0-9_]{0,31}")
ACCOUNT = re.compile(r"[A-Za-z0-9:_-]{1,128}")
MUTATION = (
    "mutation CreateIssue($input: IssueCreateInput!) { "
    "issueCreate(input: $input) { success issue { id identifier } } }"
)


def matches(pattern, text):
    return isinstance(text, str) and bool(pattern.fullmatch(text))


def validate_config(cfg):
    if not isinstance(cfg, dict) or cfg.get("source") not in ("jira", "linear"):
        raise ValueError("Choose a source.")
    to_linear = cfg["source"] == "jira"
    allowed = {"source", "completed", "priorities", "people"}
    if to_linear:
        allowed.update(("teamId", "states"))
        if not matches(UUID, cfg.get("teamId")):
            raise ValueError("Expected target team UUID.")
    else:
        allowed.update(("projectKey", "issueTypeId", "subtaskTypeId"))
        if not matches(PROJECT, cfg.get("projectKey")) or not matches(
            NUMBER, cfg.get("issueTypeId")
        ):
            raise ValueError("Expected project key and standard type ID.")
        if "subtaskTypeId" in cfg and (
            not matches(NUMBER, cfg["subtaskTypeId"])
            or cfg["subtaskTypeId"] == cfg["issueTypeId"]
        ):
            raise ValueError("Choose a distinct subtask type.")
    if cfg.keys() - allowed:
        raise ValueError("Unknown setting.")
    for field in ("completed", "people", "states", "priorities"):
        mapping = cfg.get(field, {})
        if not isinstance(mapping, dict) or len(mapping) > 5000:
            raise ValueError("Expected an object mapping.")
        for name, value in mapping.items():
            if not name.strip() or name.strip() != name:
                raise ValueError("Invalid mapping key.")
            if field == "completed":
                valid = matches(KEY, name) and (
                    matches(UUID, value)
                    if to_linear
                    else matches(KEY, value)
                    and value.startswith(cfg["projectKey"] + "-")
                )
            elif field == "priorities":
                valid = (
                    (type(value) is int and 0 <= value <= 4)
                    if to_linear
                    else matches(NUMBER, value)
                )
            else:
                valid = matches(UUID if to_linear else ACCOUNT, value)
            if not valid:
                raise ValueError("Invalid mapped value.")
    done = cfg.get("completed", {})
    if len(set(done.values())) != len(done):
        raise ValueError("Two source keys identify one target.")


def read_issues(text, to_linear):
    key, title = ("Issue key", "Summary") if to_linear else ("ID", "Title")
    reader = csv.reader(io.StringIO(text, newline=""), strict=True)
    known = {key, title, "Description", "Assignee", "Priority", "Status"}
    if to_linear:
        known.update(
            (
                "Issue id",
                "Parent key",
                "Parent",
                "Parent id",
                "Epic Link",
                "Assignee Id",
            )
        )
    else:
        known.add("Parent issue")
    aliases = {name.casefold(): name for name in known}
    headers = [aliases.get(h.casefold(), h) for h in next(reader, [])]
    if (
        not {key, title} <= set(headers)
        or len(headers) > 128
        or len({h.casefold() for h in headers}) != len(headers)
    ):
        raise ValueError("Check export headers.")
    if any(not h.strip() or h != h.strip() for h in headers):
        raise ValueError("Empty or padded column name.")
    issues = {}
    numeric = {}
    duplicates = 0
    for i, cells in enumerate(reader):
        if i >= 2000 or len(cells) != len(headers) or any("\0" in v for v in cells):
            raise ValueError("Check row size and cells.")
        row = dict(zip(headers, cells, strict=True))
        source = row[key]
        if not matches(KEY, source):
            raise ValueError("Invalid issue key.")
        if source in issues:
            if issues[source] != row:
                raise ValueError("Conflicting versions of one source key.")
            duplicates += 1
            continue
        issues[source] = row
        if to_linear and (number := row.get("Issue id")):
            if not matches(NUMBER, number) or number in numeric:
                raise ValueError("Ambiguous Jira ID.")
            numeric[number] = source
    return issues, numeric, duplicates, sorted(set(headers) - known)


def parent_of(row, to_linear, numeric):
    raw = (
        [
            row.get("Parent key"),
            row.get("Parent"),
            row.get("Parent id"),
            row.get("Epic Link"),
        ]
        if to_linear
        else [row.get("Parent issue")]
    )
    hints = {numeric.get(v.strip(), v.strip()) for v in raw if v and v.strip()}
    if not hints:
        return None
    if len(hints) != 1 or not matches(KEY, next(iter(hints))):
        raise ValueError("ambiguous or unknown parent")
    return next(iter(hints))


def adf(text):
    # Emit text nodes only. Blank paragraphs preserve blank lines.
    paragraphs = []
    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        content = [{"type": "text", "text": line}] if line else []
        paragraphs.append({"type": "paragraph", "content": content})
    return {"type": "doc", "version": 1, "content": paragraphs}


def literal(text):
    # Linear accepts Markdown. Keep markup and mentions inside a literal block.
    width = max([2] + [len(m) for m in re.findall(r"~+", text)]) + 1
    fence = "~" * width
    return f"{fence}\n{text}\n{fence}"


def create_body(row, cfg, parent):
    to_linear = cfg["source"] == "jira"
    title = row["Summary" if to_linear else "Title"].strip()
    if not title or len(title) > 255 or any(ord(ch) < 32 for ch in title):
        raise ValueError("missing or unsuitable title")
    desc = row.get("Description", "")
    if len(desc) > 16000 or desc.count("\n") > 500 or desc.count("\r") > 500:
        raise ValueError("long description")
    owner = (
        (row.get("Assignee Id", "").strip() if to_linear else None)
        or row.get("Assignee", "")
    ).strip()
    priority = row.get("Priority", "").strip()
    status = row.get("Status", "").strip()
    for field, raw in (("people", owner), ("priorities", priority)):
        if raw and raw not in cfg.get(field, {}):
            raise ValueError(f"unmapped {field}")
    if to_linear:
        fields = {"teamId": cfg["teamId"], "title": title}
        if desc:
            fields["description"] = literal(desc)
        if parent:
            fields["parentId"] = parent
        if owner:
            fields["assigneeId"] = cfg["people"][owner]
        if priority:
            fields["priority"] = cfg["priorities"][priority]
        if status:
            if status not in cfg.get("states", {}):
                raise ValueError("unmapped status")
            fields["stateId"] = cfg["states"][status]
        return {"query": MUTATION, "variables": {"input": fields}}

    type_id = cfg["issueTypeId"]
    if parent:
        type_id = cfg["subtaskTypeId"]
    fields = {
        "project": {"key": cfg["projectKey"]},
        "summary": title,
        "issuetype": {"id": type_id},
    }
    if parent:
        fields["parent"] = {"key": parent}
    if desc:
        fields["description"] = adf(desc)
    if owner:
        fields["assignee"] = {"accountId": cfg["people"][owner]}
    if priority:
        fields["priority"] = {"id": cfg["priorities"][priority]}
    return {"fields": fields}


def plan(text, config):
    validate_config(config)
    to_linear = config["source"] == "jira"
    rows, numeric, duplicates, ignored = read_issues(text, to_linear)
    done = config.get("completed", {})
    result = {
        "source": config["source"],
        "target": "linear" if to_linear else "jira",
        "post": "https://api.linear.app/graphql" if to_linear else "/rest/api/3/issue",
        "duplicates": duplicates,
        "ignoredColumns": ignored,
        "create": [],
        "skip": [],
        "review": [],
        "deferred": [],
    }
    parents = {}
    bad = {}
    for key, row in rows.items():
        try:
            parents[key] = parent_of(row, to_linear, numeric)
        except ValueError as exc:
            bad[key] = str(exc)

    # A chain is small, and checking it iteratively also covers cycles longer than two.
    for key in sorted(rows):
        if key in done:
            result["skip"].append({"source": key, "target": done[key]})
            continue
        row = rows[key]
        parent = parents.get(key)
        cursor = key
        seen = set()
        while cursor is not None:
            if (
                cursor in seen
                or cursor in bad
                or (cursor not in rows and cursor not in done)
            ):
                bad[key] = bad.get(
                    cursor, "unknown ancestor" if cursor not in rows else "parent cycle"
                )
                break
            seen.add(cursor)
            cursor = parents.get(cursor)
        if not to_linear and parents.get(parent):
            bad[key] = "nested Jira subtask needs a hierarchy decision"
        if key in bad:
            result["review"].append({"source": key, "reason": bad[key]})
            continue
        try:
            if parent and not to_linear and not config.get("subtaskTypeId"):
                raise ValueError("subtask type required")
            body = create_body(row, config, done.get(parent))
        except ValueError as exc:
            result["review"].append({"source": key, "reason": str(exc)})
            continue
        if parent and parent not in done:
            result["deferred"].append({"source": key, "awaiting": parent})
            continue
        item = {"source": key, "body": body}
        if not to_linear and row.get("Status", "").strip():
            item["check_workflow_after_create"] = row["Status"].strip()
        result["create"].append(item)
    return result
