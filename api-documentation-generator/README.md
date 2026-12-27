# API documentation generator

The order service creates a subscription with HTTP 201. Later it sends a shipment notification to a callback URL, where the consumer must return 204. This tool keeps those two contracts separate in Markdown. Independent events have their own section, including for specifications with no ordinary paths.

This is a local stdio MCP server for [SkillFlow row 6](https://github.com/rafsilva85/skillflow-bounties#active-bounties). It also runs as a standard-library CLI. The operator selects one OpenAPI 3.1 JSON file. Callers select a view. The tool does no network I/O, writes no generated files and never evaluates callback expressions.

## Try three examples

Use Python 3.12 from this directory. The following commands need no package installation.

```sh
python server.py examples/orders.json --print paths
python server.py examples/subscriptions.json --print callbacks
python server.py examples/events.json --print webhooks
```

| Fixture | Check in the Markdown |
| --- | --- |
| [Orders](examples/orders.json) | GET /orders inherits the status filter. Its limit overrides the path maximum of 100 with 50. The lookup by order number requires a path parameter and documents the shared error body. |
| [Subscriptions](examples/subscriptions.json) | The callback targets `{$request.body#/callbackUrl}` and names POST /subscriptions as its trigger. It requires a tracking number and expects 204. Use `--print all` to see the separate 201 registration response. |
| [Events](examples/events.json) | Two webhook names share one Path Item. Both receive X-Event-Id and X-Event-Type and return 202 with X-Receipt-Id. Neither event name determines a concrete endpoint URL. |

The [sample result](examples/subscriptions.md) shows both sides of a subscription. Recreate it with `python server.py examples/subscriptions.json --print all` and compare stdout.

## Connect a client

```sh
python -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m unittest -v
```

For Windows, use the Python executable under `.venv/Scripts`. Set the interpreter, script and local JSON file to absolute paths in your client's MCP configuration. A typical stdio entry looks like this.

```json
{
  "mcpServers": {
    "integration-docs": {
      "command": "/absolute/path/.venv/bin/python",
      "args": ["/absolute/path/server.py", "/absolute/path/examples/subscriptions.json"]
    }
  }
}
```

Call `api_documentation` with `{}` for the complete document or with a single argument such as `{"view":"callbacks"}`. Valid views are `all`, `paths`, `callbacks` and `webhooks`. Each call returns one Markdown text block. The server renders all views at startup and keeps that snapshot until restart. The client cannot change the file. [SKILL.md](SKILL.md) describes how to interpret the output.

Only supply a reviewed document that may be shared with the client. Summaries, operation names, status descriptions, callback expressions and enumeration values can expose internal details. Formatting them as code does not redact them. The client may transmit tool results to a hosted model.

## Interpretation and limits

- This follows the [OpenAPI 3.1 operation model](https://spec.openapis.org/oas/v3.1.1.html#operation-object), [callbacks](https://spec.openapis.org/oas/v3.1.1.html#callback-object) and [webhooks](https://spec.openapis.org/oas/v3.1.1.html#openapi-object). Use a validated, bundled input. The renderer is a summary of an integration contract. Consult the original for security requirements, servers, parameter serialization, examples, retries and complete schema constraints.
- Path parameters are inherited, then overridden by the same name and location at operation level. Summaries include media types, direct object properties, array item types, simple bounds and small scalar enums. As a documentation convention, read-only properties are omitted from request bodies and write-only properties from responses. Composed schemas are marked for source review. Nested object fields are not expanded.
- References used in rendering must be finite local object pointers beginning with `#/`. Escaped names are supported. External references, pointers through arrays, non-annotation siblings on references, boolean schemas, nested callbacks and callbacks on top-level webhooks are outside this subset. No YAML parsing or remote bundling is performed.
- Use a regular UTF-8 file up to 8 MiB with unique JSON keys. Each view is capped at 128 KiB. A displayed text field is limited to 2,048 characters. Pointer chains have a 32-hop limit and array descriptions an eight-level limit. A startup failure exits with status 2. Check syntax, version, size, supported references and file type locally. An invalid tool call returns an error without opening another file.

## Tests

`python -m unittest -v test_render` covers the Markdown and references using only the standard library. The full suite also starts the real stdio server with the pinned SDK, calls each view, changes the file underneath the running server and checks that the initial snapshot is preserved. Examples contain synthetic data. Follow the parent project's MIT license.
