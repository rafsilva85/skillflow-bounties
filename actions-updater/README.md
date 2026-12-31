# GitHub Actions dependency updater for Manus

Roll out one exact revision to several local Git checkouts. One service may
have a deliberate exception, such as a test job still running an older action.
The updater holds that checkout for review while the other services can proceed.

## Setup

Use Python 3.10+ with Git on a Unix-like system. From the skill directory
in a virtual environment, run

    python -m pip install -r requirements.txt
    python -m unittest -v

The tests use temporary local repositories. The updater needs no token,
remote, registry or running workflow. Supply a full lowercase 40-hex destination
commit verified independently against the publisher. It never resolves tags.
Use only trusted Git checkouts with normal local configuration and no concurrent
writers. Supply checkout roots with at least one commit.

## 1. Compare several services

Assume api and worker use actions/checkout@v4. A third checkout, legacy,
uses both v4 and v3. Set REV to the verified replacement commit in your shell.

    python update.py actions/checkout v4 "$REV" ../api ../worker ../legacy

The JSON array follows input order. Each ready entry has its own approval ID
and a list of uses with file, line, from and to. A row already at the target
has equal from and to values. The legacy checkout is blocked with the line
of the unexpected version. No files change on preview.

| Status | Meaning |
| --- | --- |
| ready | A worktree patch passed git apply --check |
| current | References exist and already use this commit |
| absent | No matching reference in the scanned workflows |
| blocked | Inspect the reason and resolve it manually |
| applied | Git applied the approved patch to the working tree |

## 2. Apply only the reviewed service

After reviewing the api entry, set API_ID to its approval value. Keep the
same action, old revision and destination as in the preview.

    python update.py actions/checkout v4 "$REV" ../api --approve "$API_ID"
    git -C ../api diff -- .github/workflows
    python update.py actions/checkout v4 "$REV" ../api ../worker

Expect applied, then current for api and ready for worker. No index or branch
update is requested. A checkout with pending workflow edits cannot receive
another change until those edits are settled. An approval binds the resolved
root, HEAD, request, file names, workflow bytes and patch. Switching to a
different commit or editing another workflow invalidates it. The ID detects
drift. It is public and cannot authenticate a reviewer.

## 3. Pin a reusable workflow

A job may call acme/build/.github/workflows/release.yml@stable. The complete
path distinguishes it from the build repository's other workflows.

    python update.py acme/build/.github/workflows/release.yml stable "$REV" ../api ../web

For a runnable offline version of each example, respectively, use

    python -m unittest test_update.UpdateTests.test_batch_preview_is_read_only_and_approval_is_per_repo
    python -m unittest test_update.UpdateTests.test_apply_preserves_bytes_and_index_then_previews_as_current
    python -m unittest test_update.UpdateTests.test_reusable_workflow_pinned_to_full_sha

## Scope and failure handling

Only top-level .yml and .yaml files inside .github/workflows are scanned.
The parser walks job and step uses fields. Owner and repository comparisons
ignore case, subpaths and refs match exactly. The updater replaces just the
revision in ordinary plain or quoted scalars, never reserializing YAML.
Check version annotations in comments manually. Shell strings, local actions,
container references and composite action manifests are outside its scope.

Use UTF-8 files with simple ASCII names (letters, digits, dots, dashes and
underscores). Symlinks, aliases, custom tags, merge keys, duplicate keys in
visited mappings and malformed YAML stop that checkout. This is a focused
editor, not a workflow validator. Review the actual diff before committing.

Preview exits zero even with blocked rows. An unsuccessful apply or invalid
invocation exits nonzero. Each apply rechecks the plan, then sends a single
patch to Git without staging. No cross-repository transaction or lock is
provided. Inspect any local changes before attempting recovery.

MIT, following the parent project.
