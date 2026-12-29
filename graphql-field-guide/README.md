# GraphQL API documentation generator

Point the server at a local GraphQL SDL file. Request a single query,
mutation or subscription field over MCP and receive a Markdown reference with
its arguments, defaults, return type and reachable input and output types.
The example [search reference](search.md) shows why an argument marked
`Int! = 10` is optional even though its value cannot be null.

## Install and run

Use Node.js 20+ and npm from this directory. No account or API key is needed.

```sh
npm ci --ignore-scripts
npm test
node server.mjs catalogue.graphql query search
node server.mjs catalogue.graphql mutation rename
node server.mjs catalogue.graphql subscription changed
```

With only the SDL path, the same executable starts an MCP stdio server.
Use absolute paths in the host configuration.

```json
{
  "mcpServers": {
    "graphql-guide": {
      "command": "node",
      "args": ["/absolute/path/server.mjs", "/absolute/path/catalogue.graphql"]
    }
  }
}
```

Restart the host, list tools and call `graphql_field_guide` with
`{"operation":"query","field":"search"}`. See [SKILL.md](SKILL.md) for three
worked requests. An unknown field returns a tool error and leaves the server
running. A missing file, invalid SDL or invalid schema stops startup.

## What the guide covers

The renderer uses the GraphQL schema's actual root names. It prints one root
field, then walks argument types, nested input fields, return fields, interfaces,
implementations and union members. Each named type is expanded once, including
recursive types. Standard scalars are referenced by name. A field that leads
back to the root type may therefore include that full type in its reference.
The tests exercise the real stdio transport and compare it to the local renderer.

## Boundaries

- Supply one complete regular SDL file up to 2 MiB. Merge split schemas before
  launch. Restart after editing. Introspection JSON and federation composition
  are outside this tool's scope.
- The tool never contacts a GraphQL endpoint or evaluates resolver code.
  The client selects only the operation and field. Anyone with access to this
  server may read schema text, including descriptions and default values.
  Use a schema appropriate to the host and review it before sharing output.
- The schema printer preserves standard deprecations but can omit applied
  custom directives. Consult the original SDL for those and the service for
  authorization, validation beyond types and runtime errors.
- Large connected schemas can exceed a host's context window. The output is
  documentation, not a standalone schema or executable query.

MIT license. OpenAI Codex assisted with implementation, tests and documentation.
