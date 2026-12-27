# Terraform Plan Reviewer

Review one saved Terraform plan locally or compare it with an earlier plan. The server reads the files once, keeps the summaries and serves a single read-only MCP tool over standard input and output. It never runs Terraform or needs provider credentials.

Consider a refactor where two resources remain in the plan, but one in-place update becomes a replacement and one unchanged object leaves management. The total count stays at two. The comparison in the first example exposes both changes.

## Setup

Use Python 3.11 or newer. Run the following commands in this directory. The CLI preview uses only the standard library. The MCP server and transport tests use the official Python SDK.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python -m unittest discover -v
```

On Windows, activate with `.\.venv\Scripts\Activate.ps1` in PowerShell or use the full path to the virtual environment's Python executable.

## Four runnable examples

The examples contain reduced, synthetic fragments of the [Terraform JSON plan format](https://developer.hashicorp.com/terraform/internals/json-format). They need no Terraform installation.

### 1. Compare a replacement and a removal from management

```sh
python server.py --print --plan examples/after.json --baseline examples/before.json
```

The current plan contains a delete-before-create at index 0 and a forget at index 1. Check the downtime window for the first object and who will manage the second. The comparison reports one fewer update, one fewer no-op, one additional replacement and one additional forget. The output update is counted separately.

### 2. Separate drift from planned work

```sh
python server.py --print --plan examples/partial.json
```

The plan has one create-before-delete replacement, zero standalone planned deletions and one observed deletion under drift. A create is deferred. Even though Terraform marked the plan applyable, it is incomplete. Obtain a complete plan before drawing conclusions about the whole deployment.

### 3. Check a move and an import

```sh
python server.py --print --plan examples/move-import.json
```

Entry 0 moves without changing the remote object. Entry 1 imports and updates an object. There are two entries in total. Adding moved and imported to the other counters would double-count them.

### 4. Distinguish old-object cleanup from deletion of a current object

```sh
python server.py --print --plan examples/deposed.json
```

Index 0 updates the current object. Index 1 deletes an older object at the same address.
Terraform distinguishes the old instance with an [opaque deposed key](https://developer.hashicorp.com/terraform/internals/json-format#plan-representation).
The reviewer keeps both rows and omits the key. Here `delete` and `deposed_delete` are both one.
That means zero standalone deletions of current objects. Check dependencies on the old object before cleanup.

## MCP setup

Supply absolute paths in your client's stdio server configuration. Substitute your local paths and omit both the baseline option and its argument for a single snapshot.

```json
{
  "mcpServers": {
    "terraform-review": {
      "command": "/absolute/path/to/.venv/bin/python",
      "args": [
        "-B",
        "/absolute/path/to/server.py",
        "--plan", "/absolute/path/to/examples/after.json",
        "--baseline", "/absolute/path/to/examples/before.json"
      ]
    }
  }
}
```

Ask your client to call `review_saved_plan` with `{}`. The response includes both structured content and equivalent JSON text. The tool accepts no filenames, URLs, credentials or plan contents. Restart the server to replace a snapshot, including when you regenerate a file at the same path. An invalid baseline stops startup so it cannot silently disappear from a comparison.

For your own plan, select an existing, trusted local export from [terraform show -json](https://developer.hashicorp.com/terraform/cli/commands/show) of a saved **plan**. A state export is a different format. Terraform can reveal sensitive values in plain text. Keep exports outside the repository, restrict access and never paste them into chat. Only supply files you are authorized to review. Choose generic filenames if your client logs startup arguments.

## Interpreting results

| Field under `current` | Interpretation |
| --- | --- |
| `flags`, `warnings` | Missing flags become null. A no-op plan may be inapplicable. Conflicting flags, deferred work, unknown actions, deletes, forgets and drift merit separate checks. |
| `resource_changes` | One primary action classification per entry. Replacement order matters. `create_then_forget` also leaves an object unmanaged. Moves and imports can overlap primary actions. |
| `resource_changes.deposed_delete` | Subset of `delete` targeting older objects. Subtract this from `delete` for standalone deletions of current objects. Replacements are counted separately. |
| `resource_drift`, `deferred_changes` | Observations and postponed work have their own counts. Neither is added to planned actions. |
| `output_changes`, `action_invocations`, `deferred_action_invocations` | Output actions and counts of requested or postponed actions are independent of managed object changes. |
| `review_indices` | Up to ten zero-based positions per category in the current resource_changes array. `indices_truncated` indicates more entries. All entries still contribute to the counts. |

Optional `comparison.current_minus_baseline` includes only changed counts. Positive means more in the current plan. Baseline flags and warnings remain visible even for zero deltas. No resource identity matching occurs between plans.

## Limits and verification

Each snapshot must be a regular UTF-8 JSON file up to 8 MiB. The reader rejects duplicate JSON keys, a final symlink, unsupported major versions, malformed action lists and over 10,000 combined entries across the six collections. Malformed input returns exit status 2. Empty collections may be omitted. New action sequences are marked unknown. The reviewer checks the fields it consumes, without attempting full Terraform schema validation.

The report contains fixed labels, counts, flags and offsets. It omits names, addresses, identifiers, before/after values and expression text, even where sensitivity metadata is absent. Counts and change patterns may themselves be confidential. Use an approved client. This tool cannot determine whether two plans are equivalent, enforce policy or authorize a deployment.

Tests include a real SDK client/server handshake through stdio, fixture comparisons, failed startup, an attempted path override and a file changed after startup. The skill instructions are in [SKILL.md](SKILL.md).
