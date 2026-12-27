---
name: terraform-plan-reviewer
description: Review the operator's saved Terraform plan through a local MCP server. Summarize potential deletions, replacements, moves, imports, forgotten objects, drift, deferred work and optional count differences from a baseline.
---

# Terraform Plan Reviewer

## Usage

Use the local stdio tool `review_saved_plan` in an MCP client such as Claude Code or Cursor. An operator chooses the snapshot at server startup as described in [README.md](README.md). Ask for a restart if the file changed or the user wants a different plan. Avoid asking users to paste JSON since saved plans may contain cleartext credentials.

Call the tool with an empty object.

```json
{}
```

1. Start with `current.flags` and `warnings`. State when coverage is incomplete, errored, ambiguous or unknown. An unchanged plan can have `applyable=false`. Missing flags leave eligibility undetermined.
2. Report direct deletions, the two replacement orders and removals from management separately. Of the direct deletions, `deposed_delete` counts cleanups of older objects. Subtract it from `delete` to find standalone deletions of current objects. A replacement also destroys an object. A forget leaves an unmanaged object behind. Cite `review_indices` as zero-based offsets in the current resource_changes list. Say if the list is truncated.
3. Report moves and imports as overlapping annotations. Review drift, deferred work, action invocations and output changes separately. If a new action is unknown, direct the operator to the corresponding local entry.
4. If `comparison` exists, describe nonzero changes as current minus baseline. Mention changes in coverage. Equal counts can hide a different set of resources.
5. Suggest specific checks for the operator. The summary cannot establish policy compliance, replacement availability or permission to apply a plan. Leave all changes to the operator.

## Examples

- “Would we lose a running instance?” Check delete-before-create first. Explain which local entries deserve a downtime check.
- “Did the refactor remove anything?” Separate moves, forgotten objects and replacements. Contrast counts with the baseline when supplied.
- “Is that deletion planned or already observed?” Distinguish the current resource changes from drift. Call out missing or deferred work.

For runnable examples and limitations, see the [review guide](README.md). The upstream repository lists the MIT license.
