# Database Schema Analyzer

Which tables can be loaded now, and which are waiting on a missing parent or a foreign-key cycle? This self-hostable GPT Action separates those cases.

The service accepts one sanitized JSON snapshot. It computes a conservative table-level order and reviews declared keys and child-side indexes. It has no database driver dependency, SQL endpoint, external API call or persistence layer. The SQLite tests use isolated in-memory databases.

## Run locally

Use Python 3.10 or later. From this directory in a fresh virtual environment, install the single runtime dependency and run the tests.

```sh
python3 -m pip install -r requirements.txt
python3 -B -m unittest discover -s tests -v
```

The following smoke test uses a temporary bearer credential and the loopback-only development server. Use synthetic examples. The token is discarded when the subshell exits.

```sh
(
  set -eu
  SCHEMA_ACTION_TOKEN=$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')
  export SCHEMA_ACTION_TOKEN
  python3 analyzer.py &
  server=$!
  trap 'kill "$server" 2>/dev/null || true' EXIT
  sleep 1
  kill -0 "$server"
  for data in examples/*.json
  do
    curl --fail --silent --show-error --max-time 5 \
      -H "Authorization: Bearer $SCHEMA_ACTION_TOKEN" \
      -H "Content-Type: application/json" \
      --data-binary "@$data" http://127.0.0.1:8787/analyze
    printf '\n'
  done
)
```

## Configure a GPT Action

1. Serve the WSGI factory `analyzer:create_app()` behind an HTTPS gateway. Configure a random `SCHEMA_ACTION_TOKEN` with at least 32 printable ASCII characters and no spaces in the server's secret store. Keep the development server local. Limit request sizes and rates at the gateway, disable body logging and restrict access to approved users.
2. Replace the reserved `https://schema.example.invalid` URL in [openapi.json](openapi.json) with your HTTPS origin. Follow OpenAI's [production notes](https://developers.openai.com/api/docs/actions/production) for the certificate, domain, port and timeout requirements.
3. In the GPT editor, [configure an action](https://developers.openai.com/api/docs/actions/getting-started) with this specification. Select API key authentication with the Bearer scheme. Supply the shared credential in the authentication settings. Never embed it in the schema, examples or instructions.
4. Use [SKILL.md](SKILL.md) for the GPT's analysis instructions. The operation requests confirmation because even metadata may be confidential. Test the examples against the configured host before allowing real input. Publish a privacy policy appropriate to the deployment and any sharing requirements.

The included tests cover the local code and contract. Hosted installation and organization-specific domain policies require separate checks.

## Snapshot format

Use a `tables` array with up to 64 tables from one logical namespace. Use consistent case-sensitive aliases such as `accounts`, `tenant_id` or `col_1` for actual names. Each alias has up to 64 ASCII letters, digits or underscores and cannot begin with a digit. Each table requires a unique name and 1–96 column names.

| Optional table field | Meaning |
| --- | --- |
| `primary_key` | Ordered column names. Empty when absent. |
| `unique_keys` | Lists of columns with unconditional uniqueness. |
| `indexes` | Ordered keys of ordinary, unconditional indexes. Exclude included payload columns and filtered or expression indexes. |
| `foreign_keys` | Each item pairs the local `columns` with the named `parent` and its `references` in the same order. |

Each key can contain 1–12 distinct columns. Omitted fields default to empty. Include every relevant key for each table. Missing data can produce false warnings. The schema excludes rows, SQL, credentials, comments and arbitrary properties. Sanitize names before submission. Both requests and responses are bounded to 64 KiB.

## Examples

### 1. Parent-first batches

Ask which tables in [orders.json](examples/orders.json) can load first. The reported batches are `stores`, `orders`, then `lines`. The child key is `(tenant, order_id)`. An index beginning with `(order_id, tenant)` covers both equality fields, even with an extra column afterward. Moving the extra column to the front would trigger a review.

### 2. A real cycle and its downstream dependency

Ask which tables in [cycles.json](examples/cycles.json) require joint planning. Accounts and profiles depend on each other. Invoices wait on accounts, so invoices appear in `blocked` outside the cycle. Regions can load independently. Review whether the application allows a two-pass load for nullable references.

### 3. A partial export

[partial.json](examples/partial.json) omits the orders table. The `external_parent` finding on shipments tells you which parent metadata to add. Shipments and tracking are withheld from the proposed order. Cities remain eligible.

## Interpreting a report

- `load_batches` assumes immediate constraints and requires all referenced tables to load earlier. `dependencies` lists the direct prerequisites, including those already satisfied. A self-reference is reported as a cycle.
- `missing_parent_column` and `parent_key_unverified` flag incomplete target metadata. Proving uniqueness requires the exact referenced set of columns. A wider unique key does not establish uniqueness of its prefix.
- `no_primary_key` and `review_child_index` are advisory. The index heuristic considers equality across all foreign-key columns. Check database-specific rules, collations, null behavior, index types and actual query plans before taking action.
- The tool cannot see existing rows, deferred constraints, nullable data, triggers or application ordering rules. Validate the proposed order in a disposable environment.

Malformed or inconsistent metadata returns HTTP 400. Invalid authentication returns 401, unsupported media 415 and excess size 413. For contract validation, run `python3 -m openapi_spec_validator openapi.json` with the optional `openapi-spec-validator` package installed.

MIT under the [repository license](https://github.com/rafsilva85/skillflow-bounties#license).
