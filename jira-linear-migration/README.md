# Jira ↔ Linear migration

Prepare one batch of issue-create requests from a CSV file. A local MCP server or a CLI returns the same JSON. It never submits the requests. This lets a team review field mappings and handle new destination IDs between batches without giving the tool credentials.

## Three runs

Use Python 3.11+ in this folder. The CLI uses only the standard library. All example IDs and data are synthetic.

**1. Preview a Jira export for Linear**

```sh
python server.py examples/jira.csv examples/linear.json --print
```

OPS-9 appears first in the file. Its numeric parent 10008 belongs to OPS-8. The plan prepares OPS-8, defers OPS-9 and flags OPS-10's unmapped assignee. It also reports that Components will be left out.

**2. Reconcile a successful parent**

```sh
python server.py examples/jira.csv examples/linear-resume.json --print
```

The second config adds one entry in `completed`. This simulates recording the UUID returned after a confirmed create. OPS-8 now appears in `skip` and OPS-9 is ready. Its `body.variables.input.parentId` contains that UUID. OPS-10 stays in review.

**3. Convert a Linear export to Jira Cloud**

```sh
python server.py examples/linear.csv examples/jira.json --print
```

PUB-4 already exists as DOC-38. PUB-5 becomes a subtask of DOC-38. Its source status is in `check_workflow_after_create`. Jira chooses the initial workflow state. The operator can consult the transitions available for the new issue after creation.

## MCP setup

Install the pinned Python SDK in a virtual environment.

```sh
python -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

Use absolute paths in your client configuration. On Windows the interpreter is under `.venv/Scripts/`.

```json
{
  "mcpServers": {
    "migration": {
      "command": "/path/to/jira-linear-migration/.venv/bin/python",
      "args": [
        "/path/to/jira-linear-migration/server.py",
        "/path/to/jira-linear-migration/examples/jira.csv",
        "/path/to/jira-linear-migration/examples/linear.json"
      ]
    }
  }
}
```

The only tool is `migration_plan`. It takes `{}`. The process reads the two files once. Reload by restarting the process. See [SKILL.md](SKILL.md) for the review procedure.

## Prepare one source project or team

Use a comma-separated UTF-8 CSV with one header line. A BOM and quoted multiline descriptions are supported. Header matching is case insensitive. Select only the fields you need. Duplicate headers (common with repeated Jira custom fields) require a smaller export.

| Source | Required columns | Optional columns |
|---|---|---|
| [Jira](https://support.atlassian.com/jira/kb/keep-issue-parent-child-mapping-during-csv-import-to-jira-cloud/) | Issue key, Summary | Issue ID, Parent, Parent key, Parent ID, Epic Link, Description, Assignee ID, Assignee, Priority, Status |
| [Linear](https://linear.app/docs/exporting-data) | ID, Title | Parent issue, Description, Assignee, Priority, Status |

Use human-readable source keys such as OPS-8. For Jira include Issue ID when Parent contains numeric IDs. A number must resolve inside the file. Parent hints must agree. For Linear, use a key such as PUB-4 as the parent reference. Resolve any internal UUIDs or URLs to those source keys before importing. Include the full ancestry so nested subtasks are detected. Confirm that each mapped parent has a compatible type and belongs to the intended destination.

Additional columns are named in `ignoredColumns` and their values are omitted. Comments, attachments, sprint history, rich formatting, links between issues other than parentage, and custom fields need a separate migration. A Linear source description becomes plain [Atlassian Document Format](https://developer.atlassian.com/cloud/jira/platform/apis/document/structure/) paragraphs. Jira descriptions are wrapped in a fenced Markdown block for Linear. Check the destination rendering before approving a batch.

## Configure the target

Start from an example JSON file. Keep separate files for each direction and destination.

- Set `source` to `jira` and supply the destination Linear `teamId`. For a nonempty Jira Status, supply a `states` mapping to a valid workflow state UUID in that team. Use lowercase UUIDs.
- Set `source` to `linear` and supply the destination Jira `projectKey` and standard `issueTypeId`. Children require a distinct `subtaskTypeId`. Use decimal strings for both type IDs. Confirm required fields, issue types and project-specific priorities with the [Jira create metadata](https://developer.atlassian.com/cloud/jira/platform/rest/v3/api-group-issues/).
- Map exact nonempty assignee values through `people`. A Jira Assignee ID takes precedence over the display name. Use a Linear user UUID or a Jira account ID as the target. Resolve ambiguous display names locally.
- Map exact priority values through `priorities`. Linear uses integers 0 through 4, from no priority through urgent, high, normal and low. Jira uses a configured priority ID string. Example mappings are illustrative. Empty fields are omitted and destination defaults can apply.
- Use `completed` only for confirmed source-to-target pairs. Keep a durable copy with the export and target. A Jira target must have the configured project key. The tool rejects duplicate target IDs and cannot detect a stale receipt or confirm memberships offline.

## Review a batch

Each unique key goes into one list. Identical CSV duplicates count once. Conflicting duplicates stop the entire run.

| List | Meaning |
|---|---|
| `create` | One candidate request per issue. After independent review use only its `body` with the indicated [Linear GraphQL](https://linear.app/developers/graphql) or [Jira REST](https://developer.atlassian.com/cloud/jira/platform/rest/v3/api-group-issues/#api-rest-api-3-issue-post) endpoint. |
| `review` | Correct a mapping, unsupported title or description, missing parent, cycle or incompatible hierarchy. |
| `deferred` | Wait for the parent's confirmed destination ID. Check that parent's own disposition. |
| `skip` | A receipt exists. No update is generated, even if the source later changed. |

Use a controlled importer outside this tool for any approved requests. Check for errors and save Linear's `data.issueCreate.issue.id` only on success, or Jira's returned `key` on creation. Reconcile uncertain outcomes with the destination before replaying. Running an old batch twice can cause duplicates. A successful plan does not establish that an API write will be accepted.

## Limits and testing

Supply regular local files up to 2 MiB each. Use up to 128 columns, 2,000 rows, 255 characters per title and 16,000 characters with at most 500 line breaks per description. Plans over 256 KiB fail at startup. Partition large exports along complete parent groups. On errors the CLI returns status 2 and omits paths and field values.

Only use material approved for the client. Any connected client can read the whole plan, including descriptions and mapped user IDs, and may forward it to a model. No tokens are needed. Keep credentials and unrelated columns out of both inputs.

```sh
python -m unittest -v test_migrate
.venv/bin/python -m unittest discover -v
```

The full suite also uses a real MCP stdio client, replaces the startup files, and tests the size and argument limits. The parent repository's MIT license applies.
