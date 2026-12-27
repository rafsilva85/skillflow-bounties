"""Read-only relational metadata analysis and a small WSGI adapter."""

import json
import os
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


INPUT = validator("Snapshot")
OUTPUT = validator("Report")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def keys(table):
    primary = table.get("primary_key", [])
    return ([primary] if primary else []) + table.get("unique_keys", [])


def indexes(table):
    return keys(table) + table.get("indexes", [])


def dependency_groups(parents, invalid):
    # At most 64 tables. Mutual reachability identifies exact cycle members
    # even when a different prerequisite is missing from the export.
    reachable = {}
    for start in parents:
        seen = set()
        todo = list(parents[start])
        while todo:
            node = todo.pop()
            if node in parents and node not in seen:
                seen.add(node)
                todo.extend(parents[node] - seen)
        reachable[start] = seen

    cyclic = {t for t in parents if t in reachable[t]}
    cycles = sorted({tuple(sorted(u for u in reachable[t] if t in reachable[u]))
                     for t in cyclic})
    loaded = set()
    batches = []
    while True:
        ready = sorted(t for t, deps in parents.items()
                       if t not in loaded and t not in invalid and deps <= loaded)
        if not ready:
            break
        batches.append(ready)
        loaded.update(ready)
    blocked = sorted(parents.keys() - loaded - cyclic)
    return batches, [list(group) for group in cycles], blocked


def analyze(snapshot):
    require(INPUT.is_valid(snapshot), "expected sanitized table metadata")
    tables = {}
    for table in snapshot["tables"]:
        name = table["name"]
        require(name not in tables, "duplicate table name")
        columns = set(table["columns"])
        require(all(set(k) <= columns for k in indexes(table)), "unknown key or index column")
        for fk in table.get("foreign_keys", []):
            require(set(fk["columns"]) <= columns, "unknown local foreign key column")
            require(len(fk["columns"]) == len(fk["references"]), "foreign key width mismatch")
        tables[name] = table

    parents = {name: set() for name in tables}
    invalid = set()
    findings = []
    for name in sorted(tables):
        table = tables[name]
        if not table.get("primary_key"):
            findings.append({"table": name, "code": "no_primary_key"})
        for fk in table.get("foreign_keys", []):
            parent = fk["parent"]
            parents[name].add(parent)
            ref = set(fk["references"])
            reason = None
            if parent not in tables:
                reason = "external_parent"
            elif not ref <= set(tables[parent]["columns"]):
                reason = "missing_parent_column"
            elif not any(set(k) == ref for k in keys(tables[parent])):
                reason = "parent_key_unverified"
            if reason:
                findings.append({"table": name, "code": reason, **fk})
                invalid.add(name)

            # Equality on all child fields tolerates a permuted leading
            # prefix. A different field before the last FK column breaks it.
            cols = set(fk["columns"])
            if not any(set(k[:len(cols)]) == cols for k in indexes(table)):
                findings.append({"table": name, "code": "review_child_index", **fk})

    batches, cycles, blocked = dependency_groups(parents, invalid)
    return {"load_batches": batches, "cycles": cycles, "blocked": blocked,
            "dependencies": [{"table": name, "waiting_on": sorted(parents[name])}
                             for name in sorted(parents)],
            "findings": findings}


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
                return respond("413 Payload Too Large", {"error": "split the schema into smaller exports"})
            headers = [("Content-Type", "application/json"), ("Cache-Control", "no-store"),
                       ("Content-Length", str(len(payload)))]
            if status.startswith("401"):
                headers.append(("WWW-Authenticate", "Bearer"))
            start_response(status, headers)
            return [payload]

        if environ.get("PATH_INFO") != "/analyze" or environ.get("REQUEST_METHOD") != "POST":
            return respond("404 Not Found", {"error": "expected POST /analyze"})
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
            report = analyze(json.loads(raw.decode("utf-8"), object_pairs_hook=unique))
        except (ValueError, RecursionError):
            # Avoid echoing the request, even on rejected input.
            return respond("400 Bad Request", {"error": "check JSON, table names, columns and key widths"})
        return respond("200 OK", report)

    return handle


def create_app():
    return application(os.environ.get("SCHEMA_ACTION_TOKEN"))


if __name__ == "__main__":
    with make_server("127.0.0.1", 8787, create_app()) as httpd:
        httpd.serve_forever()
