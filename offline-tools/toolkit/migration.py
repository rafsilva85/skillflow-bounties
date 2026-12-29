"""Reconcile issue identities on a repeated Jira or Linear import."""

import re


def reconcile(
    source: str, issues: list[dict], target: list[dict], state_map: dict[str, str]
) -> dict:
    """Map exported issues to create, update or unchanged, without matching titles."""
    if source not in ("jira", "linear"):
        raise ValueError("source must be jira or linear")
    dest = "linear" if source == "jira" else "jira"
    existing, seen = {}, set()
    for row in target:
        ref = row.get("external_ref")
        if not ref:
            continue
        if ref in existing:
            raise ValueError("Ambiguous external reference: " + ref)
        existing[ref] = row
    out = {
        "destination": dest,
        "create": [],
        "update": [],
        "blocked": [],
        "unchanged": [],
    }
    for item in issues:
        key = item["key"] if source == "jira" else item["identifier"]
        if not re.fullmatch(r"[A-Za-z][\w]*-\d+", key) or key in seen:
            raise ValueError("Invalid or repeated issue key: " + key)
        seen.add(key)
        if source == "jira":
            fields = item["fields"]
            name, status = fields["summary"], fields["status"]["name"]
        else:
            name, status = item["title"], item["state"]["name"]
        ref = source + ":" + key
        if not state_map.get(status):
            out["blocked"].append({"ref": ref, "unmapped_state": status})
            continue
        desired = dict(external_ref=ref, title=name, state=state_map[status])
        if ref not in existing:
            out["create"].append(desired)
            continue
        old = existing[ref]
        changes = {k: v for k, v in desired.items() if old.get(k) != v}
        if changes:
            out["update"].append({"id": old["id"], "set": changes})
        else:
            out["unchanged"].append(ref)
    return out
