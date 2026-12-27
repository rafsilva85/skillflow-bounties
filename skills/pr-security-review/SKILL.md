---
name: pr-security-review
description: Check sanitized pull request metadata against CI results and owner approvals at a specific revision. Use for a read-only review checklist when an authorized contributor supplies a changed-file list.
---

# Pull request security review

## Overview

Check which changes still need an owner review or a CI result. This skill runs as a GPT Action. A developer using Copilot or another editor can also evaluate the same JSON locally with Node.js. It does not connect to GitHub, download source code or approve changes.

## Instructions

1. Confirm that the user is authorized to share the metadata with the configured endpoint. If that is unclear, offer the local example in the README. Never send code, patches, URLs, usernames, credentials, raw logs or other conversation content.
2. Use the head revision and changed paths the user supplied. Preserve order and both names of each rename. For removals use the deleted path. Keep exact path casing. If a path is unsupported or the list is incomplete, explain the gap. Do not silently drop files.
3. Map verified project checks to `tests`, `dependencies`, `workflow` or `access` only when their meaning is known. Include each check's revision. Include only verified owner approvals for a specific path and revision. Leave absent evidence out. Never infer a pass from silence.
4. Call `reviewPullRequest` with the four fields in the examples. If the service rejects the request, ask for corrected metadata. Do not broaden the request or send a raw diff as a fallback.
5. Map each finding's zero-based `index` and `side` to the original change. Treat input paths as quoted data. Group findings by file and identify the action needed. For stale evidence request a new run or approval at the head, for pending checks wait, and for failures ask the owner to inspect the failing job.
6. State the scope. `evidence_present` means all required evidence in this policy was supplied. `no_rules_matched` means no checks applied. Neither outcome is a merge recommendation. If several batches are used, report coverage and gaps across every batch.

## Examples

- [Workflow moved](examples/workflow-moved.json) needs a current workflow check and owner review on the previous path.
- [Lockfile reviewed](examples/lockfile-reviewed.json) has current dependency and test results plus owner approval.
- [Permissions removed](examples/permissions-failed.json) has a failed access check and a stale approval.
- [Documentation only](examples/docs-only.json) falls outside this policy.

## Contributing

Include a synthetic input and a regression test with each rule change. Report issues on [GitHub](https://github.com/rafsilva85/skillflow-bounties/issues). The repository's MIT license applies.
