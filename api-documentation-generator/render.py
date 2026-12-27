"""Render the sender, payload and response contract of OpenAPI 3.1 operations."""

import json
import re
from urllib.parse import unquote

METHODS = ["get", "put", "post", "delete", "options", "head", "patch", "trace"]
GROUPS = {
    "paths": "API requests",
    "callbacks": "Callbacks tied to a request",
    "webhooks": "Independent webhooks",
}


def mapping(value):
    if not isinstance(value, dict):
        raise TypeError("Expected an object")
    return value


def literal(value):
    """Keep spec text on one line inside a Markdown code span."""
    if not isinstance(value, str) or len(value) > 2048:
        raise ValueError("Expected a short text field")
    text = " ".join(value.split())
    if any(not c.isprintable() for c in text):
        raise ValueError("Invalid display text")
    runs = re.findall(r"`+", text)
    fence = "`" * (1 + max(map(len, runs), default=0))
    return f"{fence} {text} {fence}" if runs or not text else f"{fence}{text}{fence}"


def resolve(doc, obj):
    """Follow document-local object pointers, without interpreting file or URI references."""
    seen = set()
    annotations = {}
    while "$ref" in mapping(obj):
        ref = obj["$ref"]
        if set(obj) - {"$ref", "summary", "description"}:
            raise ValueError("Reference siblings require full schema evaluation")
        if (
            not isinstance(ref, str)
            or not ref.startswith("#/")
            or ref in seen
            or len(seen) >= 32
        ):
            raise ValueError("Expected a finite local reference chain")
        for key in ("summary", "description"):
            if key in obj:
                annotations.setdefault(key, obj[key])
        seen.add(ref)
        obj = doc
        for token in unquote(ref[2:], errors="strict").split("/"):
            if re.search(r"~(?![01])", token):
                raise ValueError("Invalid JSON pointer escape")
            key = token.replace("~1", "/").replace("~0", "~")
            if not isinstance(obj, dict) or key not in obj:
                raise ValueError("Missing object reference")
            obj = obj[key]
    return {**obj, **annotations} if annotations else obj


def describe(doc, schema, depth=0):
    if depth > 8:
        raise ValueError("Array nesting too deep")
    schema = resolve(doc, schema)
    if any(
        k in schema for k in ("oneOf", "anyOf", "allOf", "not", "if", "$dynamicRef")
    ):
        return "complex schema (inspect source)"
    types = schema.get("type", "unspecified")
    types = types if isinstance(types, list) else [types]
    if not types or len(types) > 8:
        raise ValueError("Invalid type list")
    desc = " or ".join(literal(t) for t in types)
    if "array" in types and "items" in schema:
        desc += " with items of type " + describe(doc, schema["items"], depth + 1)
    if "format" in schema:
        desc += " · " + literal(schema["format"])
    for key in ("minimum", "maximum", "minLength", "maxLength"):
        if key in schema:
            if type(schema[key]) not in (int, float):
                raise ValueError("Expected numeric bound")
            desc += " · " + key + " " + literal(str(schema[key]))
    if "enum" in schema:
        values = schema["enum"]
        if not isinstance(values, list):
            raise ValueError("Invalid enumeration")
        if len(values) <= 16 and all(
            isinstance(x, (str, int, float, bool, type(None))) for x in values
        ):
            desc += " · choices " + ", ".join(
                literal(json.dumps(x, ensure_ascii=False)) for x in values
            )
        else:
            desc += " · inspect enumeration in source"
    return desc


def parameters(doc, source):
    values = source.get("parameters", [])
    if not isinstance(values, list):
        raise TypeError("Expected a list of parameters")
    result = {}
    for raw in values:
        p = resolve(doc, raw)
        location, name = p.get("in"), p.get("name")
        if location not in ("path", "query", "header", "cookie") or not isinstance(
            name, str
        ):
            raise ValueError("Invalid parameter")
        if location == "header" and name.lower() in (
            "content-type",
            "authorization",
            "accept",
        ):
            continue
        key = location, name
        if key in result:
            raise ValueError("Duplicate parameter within a scope")
        if location == "path" and p.get("required") is not True:
            raise ValueError("Path parameters must be required")
        result[key] = p
    return result


def content(doc, body, direction):
    for media, value in mapping(body.get("content", {})).items():
        schema = resolve(doc, mapping(value).get("schema", {}))
        yield "  - " + literal(media) + " · " + describe(doc, schema)
        required = schema.get("required", [])
        if not isinstance(required, list) or any(
            not isinstance(k, str) for k in required
        ):
            raise ValueError("Invalid required list")
        required = set(required)
        for key, prop in mapping(schema.get("properties", {})).items():
            prop = resolve(doc, prop)
            if prop.get("readOnly") and prop.get("writeOnly"):
                raise ValueError("Conflicting field direction")
            if (
                prop.get("readOnly")
                and direction == "request"
                or prop.get("writeOnly")
                and direction == "response"
            ):
                continue
            status = "required" if key in required else "optional"
            yield f"    - {literal(key)} · {status} · {describe(doc, prop)}"


def lines_for(doc, path, op):
    if op.get("deprecated") is True:
        yield "**Deprecated**"
    if "summary" in op:
        yield literal(op["summary"])
    if "operationId" in op:
        yield "Operation " + literal(op["operationId"])
    yield ""
    merged = parameters(doc, path)
    merged.update(parameters(doc, op))
    for (location, name), p in merged.items():
        flag = "required" if p.get("required") else "optional"
        info = describe(doc, p["schema"]) if "schema" in p else "see parameter content"
        yield f"- {location} {literal(name)} · {flag} · {info}"
    if "requestBody" in op:
        body = resolve(doc, op["requestBody"])
        yield "- Request body · " + ("required" if body.get("required") else "optional")
        yield from content(doc, body, "request")
    yield ""
    yield "**Receiver responses**"
    yield ""
    count = 0
    for code, raw in mapping(op.get("responses", {})).items():
        if code.startswith("x-"):
            continue
        response = resolve(doc, raw)
        count += 1
        yield (
            "- "
            + literal(code)
            + " · "
            + literal(response.get("description", "Description missing"))
        )
        for name, h in mapping(response.get("headers", {})).items():
            if name.lower() != "content-type":
                header = resolve(doc, h)
                yield (
                    "  - Header "
                    + literal(name)
                    + " · "
                    + describe(doc, header.get("schema", {}))
                )
        yield from content(doc, response, "response")
    if not count:
        yield "No response documented."


def operations(doc):
    for section in ("paths", "webhooks"):
        for target, raw in mapping(doc.get(section, {})).items():
            if target.startswith("x-"):
                continue
            path = resolve(doc, raw)
            for method in METHODS:
                if method not in path:
                    continue
                op = mapping(path[method])
                route = method.upper() + " " + target
                yield section, route, "", path, op
                for name, cb in mapping(op.get("callbacks", {})).items():
                    if section == "webhooks":
                        raise ValueError(
                            "Callbacks on webhooks are outside the supported subset"
                        )
                    for expression, item in resolve(doc, cb).items():
                        if expression.startswith("x-") or expression in (
                            "summary",
                            "description",
                        ):
                            continue
                        callback = resolve(doc, item)
                        for verb in METHODS:
                            if verb in callback:
                                child = mapping(callback[verb])
                                if child.get("callbacks"):
                                    raise ValueError("Nested callbacks are unsupported")
                                origin = (
                                    "Triggered by "
                                    + literal(route)
                                    + " · callback "
                                    + literal(name)
                                )
                                yield (
                                    "callbacks",
                                    verb.upper() + " " + expression,
                                    origin,
                                    callback,
                                    child,
                                )


def generate(doc, view="all"):
    if not isinstance(view, str) or (view != "all" and view not in GROUPS):
        raise ValueError("Unknown view")
    version = mapping(doc).get("openapi")
    if not isinstance(version, str) or not re.fullmatch(r"3\.1\.\d+", version):
        raise ValueError("Expected an OpenAPI 3.1 document")
    info = mapping(doc.get("info"))
    title = literal(info.get("title"))
    head = f"# {title} · {literal(info.get('version'))}"
    groups = {k: [] for k in GROUPS if view in ("all", k)}
    remaining = 128 * 1024
    for group, route, origin, path, op in operations(doc):
        if group not in groups:
            continue
        sender = "Consumer → provider" if group == "paths" else "Provider → consumer"
        heading = [f"### {literal(route)}", "", sender]
        if origin:
            heading.extend(["", origin])
        for line in [*heading, ""]:
            groups[group].append(line)
            remaining -= len(line.encode()) + 1
        for line in lines_for(doc, path, op):
            remaining -= len(line.encode()) + 1
            if remaining < 0:
                raise ValueError("Documentation too large")
            groups[group].append(line)
        groups[group].append("")
    output = [head, ""]
    for group, rows in groups.items():
        output.extend(["## " + GROUPS[group], ""])
        if group == "webhooks" and rows:
            output.extend(
                [
                    "Targets are event names. The consumer supplies the receiving URL.",
                    "",
                ]
            )
        output.extend(rows or ["No operations declared.", ""])
    result = re.sub(r"\n{3,}", "\n\n", "\n".join(output).rstrip()) + "\n"
    if len(result.encode()) > 128 * 1024:
        raise ValueError("Documentation too large")
    return result
