"""Summarize lifecycle disruption without emitting resource attributes."""


def review_plan(resource_changes: list[dict], protected: list[str]) -> dict:
    """Check delete ordering, replacement exposure and moved addresses."""
    summary = {"replacements": [], "deletes": [], "moves": [], "review": []}
    for r in resource_changes:
        address = r["address"]
        prior = r.get("previous_address", address)
        if prior != address:
            summary["moves"].append({"from": prior, "to": address})
        actions = r["change"]["actions"]
        if actions in (["delete", "create"], ["create", "delete"]):
            summary["replacements"].append(
                {"address": address, "destroy_first": actions[0] == "delete"}
            )
        elif actions == ["delete"]:
            summary["deletes"].append(address)
        elif actions not in (["no-op"], ["read"], ["create"], ["update"]):
            summary["review"].append(
                {"address": address, "reason": "unrecognized action sequence"}
            )
        if "delete" in actions and (address in protected or prior in protected):
            summary["review"].append(
                {"address": address, "reason": "protected resource deletion"}
            )
    return summary
