"""Draft meeting actions with exact source evidence and revision checks."""

import json
import os
import re
from pathlib import Path
from secrets import compare_digest
from wsgiref.simple_server import make_server

from jsonschema import Draft202012Validator


LIMIT = 64 * 1024
SPEC = json.loads(Path(__file__).with_name("openapi.json").read_text(encoding="utf-8"))


def validator(name):
    return Draft202012Validator({
        "components": SPEC["components"],
        "$ref": "#/components/schemas/" + name,
    })


INPUT = validator("Transcript")
OUTPUT = validator("Report")


def require(condition, message):
    if not condition:
        raise ValueError(message)


FIELDS = ("owner", "task", "due")


def grounded(value, text):
    """Exact quotes with ASCII boundaries so Ann does not match Joanne."""
    if not value or value.strip() != value:
        return False
    token = r"[A-Za-z0-9_]"
    left = rf"(?<!{token})" if re.match(token, value[0]) else ""
    right = rf"(?!{token})" if re.match(token, value[-1]) else ""
    return re.search(left + re.escape(value) + right, text) is not None


def reconcile(transcript):
    require(INPUT.is_valid(transcript), "invalid transcript structure")
    lines = transcript["lines"]
    require(all(text.strip() and "\n" not in text and "\r" not in text for text in lines),
            "one nonblank string per line")
    seen, roots, items = {}, {}, {}
    review, evidence = [], []
    previous_line = 0

    def consider(event):
        event_id, line, quote, kind = (event[k] for k in ("id", "line", "quote", "kind"))
        if line > len(lines) or not grounded(quote, lines[line - 1]):
            return "line_or_quote_mismatch"
        if kind == "suggest":
            return "suggestion"
        changes = {k: {"value": event[k], "line": line} for k in FIELDS if k in event}
        if any(not grounded(value["value"], quote) for value in changes.values()):
            return "field_not_in_quote"

        if kind == "create":
            if "prior" in event or not {"owner", "task"} <= changes.keys():
                return "incomplete_assignment"
            for item in items.values():
                if "resolution" not in item and all(
                    item[k]["value"] == event[k] for k in ("task", "owner")
                ):
                    return "possible_duplicate"
            root = event_id
            item = {"root": root, "history": []}
            items[root] = item
        else:
            prior = event.get("prior")
            if prior not in roots:
                return "unknown_reference"
            root = roots[prior]
            item = items[root]
            if "resolution" in item:
                return "already_closed"
            if item["current"] != prior:
                return "stale_reference"
            if kind == "amend":
                if not changes:
                    return "no_changed_fields"
            elif changes:
                return "closure_has_edits"
            else:
                item["resolution"] = kind

        item.update(changes)
        item["current"] = event_id
        item["history"].append(event_id)
        roots[event_id] = root
        evidence.append({"id": event_id, "line": line, "quote": quote, "kind": kind})
        return None

    for event in transcript["events"]:
        event_id = event["id"]
        if event_id in seen:
            require(seen[event_id] == event, "same ID with different event data")
            continue
        seen[event_id] = event
        # JSON Schema considers 1.0 an integer. Normalize before indexing.
        line = int(event["line"])
        require(line >= previous_line, "events are out of order")
        previous_line = line
        reason = consider({**event, "line": line})
        if reason:
            review.append({"id": event_id, "line": line, "reason": reason})
    return {"open": [item for item in items.values() if "resolution" not in item],
            "closed": [item for item in items.values() if "resolution" in item],
            "review": review, "evidence": evidence}


def unique(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs), "duplicate JSON property")
    return result


def application(token):
    """Construct the application from a server-side secret, never a request field."""
    require(isinstance(token, str) and token.isascii() and token.isprintable()
            and len(token) >= 32 and " " not in token, "set a long random bearer token")

    def handle(environ, start_response):
        def respond(status, data):
            payload = json.dumps(data, separators=(",", ":")).encode()
            if len(payload) > LIMIT:
                return respond("413 Payload Too Large", {"error": "use a shorter meeting excerpt"})
            headers = [("Content-Type", "application/json"), ("Cache-Control", "no-store"),
                       ("Content-Length", str(len(payload)))]
            if status.startswith("401"):
                headers.append(("WWW-Authenticate", "Bearer"))
            start_response(status, headers)
            return [payload]

        if environ.get("PATH_INFO") != "/review" or environ.get("REQUEST_METHOD") != "POST":
            return respond("404 Not Found", {"error": "expected POST /review"})
        auth = environ.get("HTTP_AUTHORIZATION", "")
        if not auth.isascii() or not compare_digest(auth, "Bearer " + token):
            return respond("401 Unauthorized", {"error": "bearer token required"})
        if environ.get("CONTENT_TYPE", "").split(";", 1)[0].strip().lower() != "application/json":
            return respond("415 Unsupported Media Type", {"error": "expected application/json"})
        try:
            length = int(environ.get("CONTENT_LENGTH") or "0")
            if length > LIMIT:
                return respond("413 Payload Too Large", {"error": "request too large"})
            require(length > 0, "empty request")
            raw = environ["wsgi.input"].read(length)
            require(len(raw) == length, "incomplete request")
            report = reconcile(json.loads(raw.decode("utf-8"), object_pairs_hook=unique))
        except (ValueError, RecursionError):
            # Avoid echoing the request, even on rejected input.
            return respond("400 Bad Request", {"error": "check lines, events, ordering and event IDs"})
        return respond("200 OK", report)

    return handle


def create_app():
    return application(os.environ.get("MEETING_ACTION_TOKEN"))


if __name__ == "__main__":
    with make_server("127.0.0.1", 8787, create_app()) as httpd:
        httpd.serve_forever()
