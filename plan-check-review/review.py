"""Read a saved Terraform JSON plan and expose check results, never plan text."""

import json
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

PAGE_SIZE = 20
MAX_BYTES = 32 * 1024 * 1024
STATES = ("pass", "fail", "error", "unknown", "unrecognized")
ACTIONS = {
    ("no-op",): "no_op",
    ("read",): "read",
    ("create",): "create",
    ("update",): "update",
    ("delete",): "delete",
    ("forget",): "forget",
    ("delete", "create"): "destroy_then_create",
    ("create", "delete"): "create_then_destroy",
    ("create", "forget"): "create_then_forget",
}
REASONS = {
    "replace_because_tainted": "tainted",
    "replace_because_cannot_update": "cannot_update",
    "replace_by_request": "requested",
    "replace_by_triggers": "triggered",
}


class InvalidPlan(ValueError):
    """Never put input strings, raw parser errors or paths into client errors."""


def require(condition):
    if not condition:
        raise InvalidPlan("Expected a Terraform 1.x JSON plan with well-formed check and change rows.")


def unique_object(pairs):
    data = dict(pairs)
    require(len(data) == len(pairs))
    return data


def rows(obj, key):
    entries = obj.get(key, [])
    require(isinstance(entries, list) and all(isinstance(x, dict) for x in entries))
    return entries


def status(obj):
    raw = obj.get("status")
    require(isinstance(raw, str) and bool(raw))
    return raw if raw in STATES else "unrecognized"


def action_info(index, row):
    change = row.get("change")
    require(isinstance(change, dict))
    actions = change.get("actions")
    require(isinstance(actions, list) and actions and all(isinstance(a, str) for a in actions))
    action = ACTIONS.get(tuple(actions), "unrecognized")
    item = {"change_row": index, "action": action}
    if action in ("destroy_then_create", "create_then_destroy", "create_then_forget"):
        paths = change.get("replace_paths", [])
        require(isinstance(paths, list) and all(isinstance(p, list) for p in paths))
        reason = row.get("action_reason")
        require(reason is None or isinstance(reason, str))
        item.update(replace_path_count=len(paths), reason=REASONS.get(reason, "unspecified"))
    return item


def change_index(plan):
    # A replacement can leave a deposed object at exactly the same address.
    current = defaultdict(list)
    deposed = Counter()
    for i, row in enumerate(rows(plan, "resource_changes")):
        address = row.get("address")
        require(isinstance(address, str) and bool(address))
        if "deposed" in row:
            require(isinstance(row["deposed"], str) and bool(row["deposed"]))
            deposed[address] += 1
        else:
            current[address].append(action_info(i, row))
    return current, deposed


def correlate(instance, current, deposed):
    addr = instance.get("address", {})
    require(isinstance(addr, dict))
    key = addr.get("to_display")
    if not isinstance(key, str) or not key:
        return {"match": "missing_address"}
    matches = current.get(key, [])
    result = {"deposed_rows": deposed[key]}
    if len(matches) == 1:
        result.update(match="current", **matches[0])
    else:
        result["match"] = "ambiguous" if matches else "no_current_row"
    return result


def review(plan):
    require(isinstance(plan, dict))
    version = plan.get("format_version")
    require(isinstance(version, str) and re.fullmatch(r"1\.[0-9]+", version))
    # State JSON can also have checks. Require a plan-specific marker.
    require(any(k in plan for k in ("planned_values", "resource_changes", "applyable", "errored")))
    flags = {k: plan.get(k) for k in ("errored", "complete", "applyable")}
    require(all(type(plan[k]) is bool for k in flags if k in plan))
    current, deposed = change_index(plan)
    objects, instances = Counter(), Counter()
    findings = []
    for i, group in enumerate(rows(plan, "checks")):
        group_state = status(group)
        objects[group_state] += 1
        addr = group.get("address", {})
        require(isinstance(addr, dict))
        is_resource = addr.get("kind") == "resource"
        before = len(findings)
        for j, instance in enumerate(rows(group, "instances")):
            state = status(instance)
            instances[state] += 1
            if state == "pass":
                continue
            item = {"check": i, "instance": j, "aggregate": group_state, "status": state}
            if is_resource:
                item.update(correlate(instance, current, deposed))
            else:
                item["match"] = "not_resource"
            findings.append(item)
        if group_state != "pass" and len(findings) == before:
            findings.append({"check": i, "instance": None, "aggregate": group_state,
                             "status": group_state, "match": "aggregate_only"})

    def counts(counter):
        return {k: counter[k] for k in STATES}

    return {"flags": flags, "checks_present": "checks" in plan,
            "objects": counts(objects), "instances": counts(instances),
            "findings": findings}


def load(path):
    try:
        with Path(path).open("rb") as stream:
            raw = stream.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise InvalidPlan("Plan exceeds the 32 MiB local input limit.")
        plan = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_object,
                          parse_constant=lambda _: require(False))
        return review(plan)
    except InvalidPlan:
        raise
    except (OSError, ValueError, RecursionError):
        raise InvalidPlan("Cannot read the input as a local UTF-8 JSON plan.") from None


def page(summary, number):
    all_rows = summary["findings"]
    pages = max(1, (len(all_rows) + PAGE_SIZE - 1) // PAGE_SIZE)
    if type(number) is not int or not 1 <= number <= pages:
        return {"error": "Page outside results", "pages": pages}
    start = (number - 1) * PAGE_SIZE
    return {**summary, "page": number, "pages": pages, "total_findings": len(all_rows),
            "findings": all_rows[start:start + PAGE_SIZE]}


def serve(summary):
    from mcp.server.fastmcp import FastMCP
    from mcp.types import ToolAnnotations

    server = FastMCP("Terraform plan check review")

    @server.tool(structured_output=True, annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
    def review_plan_checks(page_number: int = 1) -> dict[str, Any]:
        """Review non-passing Terraform checks and matching actions. Pages start at 1.
        Indices into checks, instances and resource_changes start at 0.
        No findings does not establish that the plan is safe to apply.
        """
        return page(summary, page_number)

    server.run(transport="stdio")


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", help="Path to a local terraform show -json export")
    parser.add_argument("--print", action="store_true", dest="print_all",
                        help="Print the entire redacted review instead of serving MCP")
    args = parser.parse_args()
    try:
        report = load(args.plan)
    except InvalidPlan as exc:
        parser.error(str(exc))
    if args.print_all:
        print(json.dumps(report, indent=2))
    else:
        serve(report)
