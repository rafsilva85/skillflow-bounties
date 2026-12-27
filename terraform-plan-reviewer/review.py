"""Bounded, value-blind review of a decoded Terraform show -json plan."""

import re

MAX_CHANGES = 10_000
MAX_INDICES = 10
MAX_ACTIONS = 16
MAX_TOKEN_LENGTH = 128

_INVALID = "Invalid Terraform plan JSON."
_UNSUPPORTED = "Unsupported Terraform plan format."
_LIMIT = "Terraform plan exceeds review limits."

# Order matters. In particular, forgetting a resource does not destroy it.
_RESOURCE_ACTIONS = {
    ("create",): "create",
    ("update",): "update",
    ("delete",): "delete",
    ("read",): "read",
    ("no-op",): "no_op",
    ("delete", "create"): "delete_then_create",
    ("create", "delete"): "create_then_delete",
    ("forget",): "forget",
    ("create", "forget"): "create_then_forget",
}
_OUTPUT_ACTIONS = {
    ("create",): "create",
    ("update",): "update",
    ("delete",): "delete",
    ("no-op",): "no_op",
}
_RESOURCE_KEYS = (*_RESOURCE_ACTIONS.values(), "unknown", "moved", "imported", "deposed_delete")
_OUTPUT_KEYS = (*_OUTPUT_ACTIONS.values(), "unknown")
_FLAGS = ("complete", "errored", "applyable")
_SECTIONS = {
    "resource_changes": list,
    "resource_drift": list,
    "deferred_changes": list,
    "output_changes": dict,
    "action_invocations": list,
    "deferred_action_invocations": list,
}


def _require(condition):
    if not condition:
        raise ValueError(_INVALID)


def _limit(size, maximum):
    if size > maximum:
        raise ValueError(_LIMIT)


def _token(value):
    _require(type(value) is str)
    _limit(len(value), MAX_TOKEN_LENGTH)
    _require(bool(value.strip()))


def _actions(change):
    _require(type(change) is dict)
    actions = change.get("actions")
    _require(type(actions) is list and actions)
    _limit(len(actions), MAX_ACTIONS)
    for action in actions:
        _token(action)
    return tuple(actions)


def _record(entry):
    """Classify one action sequence, retaining overlapping markers."""
    _require(type(entry) is dict)
    _require("actions" not in entry and "importing" not in entry)
    for field in ("address", "previous_address", "mode", "name", "type", "provider_name",
                  "module_address", "deposed", "action_reason"):
        if field in entry:
            _require(type(entry[field]) is str and entry[field].strip())
    if "index" in entry:
        index = entry["index"]
        _require(type(index) is str or (type(index) is int and index >= 0))
    if "index_unknown" in entry:
        _require(type(entry["index_unknown"]) is bool)
    change = entry.get("change")
    actions = _actions(change)
    _require("previous_address" not in change)
    labels = [_RESOURCE_ACTIONS.get(actions, "unknown")]
    # The same address can have both a current object and older instances.
    # Preserve the delete warning and total without disclosing the opaque key.
    if actions == ("delete",) and "deposed" in entry:
        labels.append("deposed_delete")
    if "previous_address" in entry:
        labels.append("moved")
    if "importing" in change:
        metadata = change["importing"]
        _require(type(metadata) is dict)
        if "id" in metadata:
            _require(type(metadata["id"]) is str)
        if "unknown" in metadata:
            _require(type(metadata["unknown"]) is bool)
        labels.append("imported")
    return labels, actions


def _deferred(entry, field):
    _require(type(entry) is dict)
    _token(entry.get("reason"))
    _require(type(entry.get(field)) is dict)
    return entry[field]


def _sections(plan):
    _require(type(plan) is dict)
    version = plan.get("format_version")
    _require(type(version) is str)
    if not re.fullmatch(r"1\.[0-9]{1,12}", version):
        raise ValueError(_UNSUPPORTED)

    # An exported state has "values". A plan may omit all empty collections.
    _require("values" not in plan)
    _require(any(key in plan for key in _SECTIONS) or "planned_values" in plan or plan.get("errored") is True)
    for key in _FLAGS:
        if key in plan:
            _require(type(plan[key]) is bool)
    for key in ("terraform_version", "timestamp"):
        if key in plan:
            _token(plan[key])
    for key in ("planned_values", "proposed_unknown", "configuration", "variables", "prior_state"):
        if key in plan:
            _require(type(plan[key]) is dict)

    sections = {}
    total = 0
    for field, expected in _SECTIONS.items():
        section = plan.get(field, expected())
        _require(type(section) is expected)
        total += len(section)
        _limit(total, MAX_CHANGES)
        sections[field] = section
    return sections


def review_plan(plan: dict) -> dict:
    """Summarize changes without granting approval or evaluating expressions.

    Only resource_changes supplies zero-based review indices. Move, import and
    deposed-delete counts overlap primary actions. All values are ignored.
    Malformed input raises a fixed-message ValueError.
    """
    sections = _sections(plan)
    flags = {field: plan.get(field) for field in _FLAGS}
    indices = {key: [] for key in _RESOURCE_KEYS if key != "no_op"}
    result = {"flags": flags}
    truncated = False
    deletes = forgets = False

    for section in ("resource_changes", "resource_drift", "deferred_changes"):
        records = sections[section]
        counts = dict.fromkeys(_RESOURCE_KEYS, 0)
        counts["total"] = len(records)
        for index, entry in enumerate(records):
            if section == "deferred_changes":
                entry = _deferred(entry, "resource_change")
            labels, actions = _record(entry)
            for label in labels:
                counts[label] += 1
                if section == "resource_changes" and label != "no_op":
                    if len(indices[label]) < MAX_INDICES:
                        indices[label].append(index)
                    else:
                        truncated = True
            if section == "resource_changes":
                # Future action sequences can still explicitly contain deletion.
                deletes |= "delete" in actions
                forgets |= "forget" in actions
        result[section] = counts

    outputs = sections["output_changes"]
    output_counts = dict.fromkeys(_OUTPUT_KEYS, 0)
    output_counts["total"] = len(outputs)
    for name, change in outputs.items():
        _require(type(name) is str and name.strip())
        actions = _actions(change)
        _require("importing" not in change and "previous_address" not in change)
        output_counts[_OUTPUT_ACTIONS.get(actions, "unknown")] += 1
    result["output_changes"] = output_counts

    for section in ("action_invocations", "deferred_action_invocations"):
        invocations = sections[section]
        for entry in invocations:
            if section == "deferred_action_invocations":
                entry = _deferred(entry, "action_invocation")
            _require(type(entry) is dict)
            _require(type(entry.get("address")) is str and entry["address"].strip())
        result[section] = len(invocations)

    # The strings below are constants, even for unknown future operations.
    unknown = any(result[s]["unknown"] for s in (
        "resource_changes", "resource_drift", "deferred_changes", "output_changes"
    ))
    resources = result["resource_changes"]
    deferred = result["deferred_changes"]["total"] or result["deferred_action_invocations"]
    visible = (
        resources["total"] != resources["no_op"] or resources["moved"] or resources["imported"]
        or output_counts["total"] != output_counts["no_op"] or result["resource_drift"]["total"]
        or result["action_invocations"]
    )
    ambiguous = (
        (flags["applyable"] is True and (not visible or flags["errored"] is True))
        or (flags["complete"] is True and deferred)
    )
    conditions = {
        "errored": flags["errored"] is True,
        "incomplete": flags["complete"] is False,
        "not_applyable": flags["applyable"] is False,
        "missing_flags": None in flags.values(),
        "ambiguous": ambiguous,
        "deferred": deferred,
        "action_invocations": result["action_invocations"],
        "unknown_actions": unknown,
        "deletes": deletes,
        "forgets": forgets,
        "drift": result["resource_drift"]["total"],
    }
    result["review_indices"] = indices
    result["indices_truncated"] = truncated
    result["warnings"] = [code for code, present in conditions.items() if present]
    return result
