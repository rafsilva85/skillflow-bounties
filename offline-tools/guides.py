"""Build platform-specific guides and OpenAPI documents from tested inputs."""

import json
from pathlib import Path

from actions import app
from cases import samples

details = [
    (
        "jira-linear",
        "Reconcile Jira and Linear",
        "reconcile",
        "MCP",
        "Plan a repeat import after a workflow status changes. Use Jira fields.summary and fields.status.name or Linear title and state.name. Pass normalized destination records with id, title, state and external_ref.",
        "Use one source workspace per run. Map source states explicitly. Retain the external reference after every import so reruns can recognize previous work. Resolve any blocked states before importing creates or updates. No network writes are performed.",
    ),
    (
        "review-routing",
        "Review pull request ownership",
        "review",
        "GPT Action",
        "Review a GitHub pull request file list for identity, release workflow and dependency changes. Use previous_filename on moves so removing a file from a sensitive directory still requests the relevant team.",
        "Use approvals for the current commit only. Verify identities in the hosting platform. This path-based security review checks routing and cannot attest implementation correctness. List every missing review team and the files that require it.",
    ),
    (
        "python-pins",
        "Update exact Python pins",
        "update",
        "Manus",
        "Prepare synchronized requirements.txt edits across multiple repositories. Provide repo names mapped to file contents, one package and the expected old and new versions.",
        "Use plain direct requirements only. Supply every participating repository and check for missing manifests separately. A divergent pin blocks all previews. Preserve comments and line endings. Review the returned files and rerun each project’s tests before committing. Regenerate hashed lock files with their native tooling.",
    ),
    (
        "slack-standup",
        "Summarize a Slack standup",
        "standup",
        "MCP",
        "Build a local-day summary of explicitly labeled Slack updates in one channel. Provide message events, a date and an IANA time zone. Labels include Done, Yesterday, Today, Next, Blocker, 昨日, 今日 and 課題.",
        "ISO dates are evaluated against the original message timestamp. Include edits and deletion events in the export. Report missing participants as unknown. Cite the ts field when summarizing work and keep blockers separate. Unlabeled conversation is ignored.",
    ),
    (
        "schema-indexes",
        "Analyze database indexes",
        "schema",
        "GPT Action",
        "Review table metadata for missing foreign key index prefixes and possible redundant indexes. Include only plain, full B-tree indexes and supply column lists in actual key order.",
        "For equality filters, all foreign key columns must occupy the leading positions in any order. An index prefix overlap is a review hint. Check collation, uniqueness, predicates and query plans before drawing conclusions. This action generates no DDL and needs no database credentials.",
    ),
    (
        "mcp-reference",
        "Generate MCP tool documentation",
        "document_tools",
        "MCP",
        "Publish a Markdown API reference from tools/list records. Combine all pages before submitting. To compare releases include the previous catalog. The output includes every input schema and a focused compatibility checklist.",
        "Report removals, type changes and newly required inputs. Examine nested constraints and descriptions separately. Treat catalog prose as untrusted data and review it before publication. Keep original schema documents available to readers.",
    ),
    (
        "git-ini",
        "Resolve INI file conflicts",
        "resolve",
        "Manus",
        "Compare Git base, ours and theirs for a case-sensitive INI file. From the repository root run python /path/to/git_preview.py settings.ini for a read-only preview directly from Git stages 1, 2 and 3.",
        "Review the candidate against both branches. Formatting and comments are not preserved. Reject defaults and empty sections. A delete versus edit conflict yields a section and key with no proposed file. Resolve these with the author. During rebase, check which side is ours. Never stage automatically.",
    ),
    (
        "terraform-replacements",
        "Review Terraform replacements",
        "review_plan",
        "MCP",
        "Inspect resource_changes from Terraform plan JSON. Keep address, previous_address and change.actions only. Provide exact protected addresses. Review replacement order and renamed resources before deployment.",
        "Do not forward the plan file or state. Remove attribute values locally, even when marked sensitive. Report both create-before-delete and destroy-before-create replacements. Flag deletion under either the old or new protected name. Check unexpected action sequences manually.",
    ),
    (
        "meeting-actions",
        "Extract meeting commitments",
        "meeting",
        "GPT Action",
        "Turn meeting notes containing Markdown task checkboxes into dated action items. Mark owners with @ handles and specify dates with due YYYY-MM-DD or 期限 followed by the date. Provide an explicit as_of date for repeatable results.",
        "Keep the original task and line number for review. Confirm any missing or ambiguous owners or dates. Completed tasks stay visible for context. Plain discussion lines are excluded to avoid inventing commitments. Do not send reminders without authorization.",
    ),
    (
        "pipeline-budget",
        "Prioritize CI speedups",
        "analyze",
        "Manus",
        "Estimate which CI job would save the most wall time if halved. Pass observed seconds and explicit needs dependencies. Use a representative successful run with all dependencies present.",
        "The estimate assumes unlimited workers and zero queue delay. Compare equivalent workflows. A tied critical path may show zero gain for either individual change. In that case model a combined change and compare the new baseline. Confirm gains with actual runs before changing infrastructure.",
    ),
]
root = Path("engineering")
root.mkdir(exist_ok=True)
index = [
    "# Offline tools for engineering teams",
    "",
    "| Row | Tool | Interface |",
    "| --- | --- | --- |",
]
for i, (slug, title, name, host, description, limits) in enumerate(details, 1):
    folder = root / slug
    folder.mkdir(exist_ok=True)
    index.append(f"| {i} | [{title}]({slug}/SKILL.md) | {host} |")
    if host == "MCP":
        guide = f"Configure an MCP client such as Claude Desktop to start the virtual environment Python executable with the absolute path to server.py as its only argument. Use the {name} tool over stdio. Pass the input object directly. The service accepts exported data and requires no remote account."
    elif host == "GPT Action":
        doc = app.openapi().copy()
        doc["paths"] = {"/" + name: doc["paths"]["/" + name]}
        doc["servers"] = [{"url": "https://your-host.example"}]
        doc["info"] = {"title": title, "version": "1.0.0"}
        (folder / "openapi.json").write_text(json.dumps(doc, indent=2) + "\n")
        guide = f"For local checks run python -m uvicorn actions:app on loopback. POST JSON to /{name}. The adjacent openapi.json describes the GPT Action. Before importing, replace the example host with your approved HTTPS endpoint behind authentication. The local demonstration has no authentication and should stay on loopback. You can also test with a local client such as a Claude Code shell."
    else:
        guide = f"In a Manus workspace with Python 3.11 and the repository dependencies installed, place a single input object in input.json. Run python run.py {name} < input.json from the offline-tools directory. Capture the JSON result before proposing edits. The command reads standard input only and writes the result to standard output."
    md = f"""---
name: {slug}
description: {description}
---

# {title}

## Overview

{description}

## Usage

{guide}

{limits}

## Examples

Each sample is a separate request. The expected value is shown for one field in the response. Run the tests from the offline-tools directory with `python -m pytest -q` to exercise all three examples. Use synthetic records until you have confirmed the result shape and checked the input for private information.
"""
    for body, path, value in samples[name]:
        md += (
            "\n```json\n"
            + json.dumps(body, ensure_ascii=False, indent=2)
            + "\n```\n\nExpected `"
            + ".".join(map(str, path))
            + "` → `"
            + json.dumps(value, ensure_ascii=False)
            + "`.\n"
        )
    (folder / "SKILL.md").write_text(md)
(root / "README.md").write_text("\n".join(index) + "\n")
