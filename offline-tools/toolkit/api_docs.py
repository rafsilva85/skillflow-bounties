"""Generate change-aware documentation from MCP tools/list data."""

import json


def document_tools(tools: list[dict], previous: list[dict] | None = None) -> dict:
    """Generate Markdown and a list of compatibility concerns for a tool release."""

    def index(items):
        by_name = {t["name"]: t for t in items}
        if len(items) != len(by_name):
            raise ValueError("Duplicate tool name")
        return by_name

    old, new = index(previous or []), index(tools)
    changes = [f"{n}: removed tool" for n in sorted(old.keys() - new.keys())]
    lines = ["# Tool reference"]
    for name, tool in sorted(new.items()):
        schema = tool["inputSchema"]
        props = schema.get("properties", {})
        required = set(schema.get("required", []))
        if name in old:
            before = old[name]["inputSchema"]
            fields = before.get("properties", {})
            changes.extend(
                f"{name}: now requires {k}"
                for k in sorted(required - set(before.get("required", [])))
            )
            for k, desc in sorted(fields.items()):
                if k not in props:
                    changes.append(f"{name}: removed input {k}")
                elif desc.get("type") != props[k].get("type"):
                    changes.append(f"{name}: changed type of {k}")
        lines.extend(["", f"## {name}", tool.get("description", ""), ""])
        for k, desc in sorted(props.items()):
            mode = "required" if k in required else "optional"
            kind = desc.get("type", "see schema")
            lines.append(f"- `{k}` ({kind}, {mode}) {desc.get('description', '')}")
        lines.extend(
            [
                "",
                "~~~json",
                json.dumps(schema, indent=2, ensure_ascii=False, sort_keys=True),
                "~~~",
            ]
        )
    return {"markdown": "\n".join(lines) + "\n", "review": changes}
