# Pull request security review

A read-only GPT Action for checking CI and code-owner evidence against a pull request's current commit. It turns a sanitized list of changes into file-specific review requests. For example, moving a workflow into an archive still requires evidence for the original path.

## Run locally

Use Node.js 22 or 24. The handler and tests have no package dependencies. From this directory run the commands below.

```sh
node --test review.test.mjs
node --input-type=module -e "import {review} from './review.mjs'; import {readFileSync} from 'node:fs'; console.log(review(JSON.parse(readFileSync('examples/workflow-moved.json'))))"
```

The first example returns the following report.

```json
{
  "outcome": "review_needed",
  "files": 1,
  "required": ["owner", "tests", "workflow"],
  "findings": [
    {"index": 0, "side": "previousPath", "kind": "workflow", "state": "stale"},
    {"index": 0, "side": "previousPath", "kind": "owner", "state": "missing"}
  ]
}
```

| Input | What the reviewer should do |
| --- | --- |
| [Workflow moved](examples/workflow-moved.json) | Ask for a fresh workflow run and owner review for the old location. |
| [Lockfile reviewed](examples/lockfile-reviewed.json) | Report that all required evidence was supplied. |
| [Permissions removed](examples/permissions-failed.json) | Investigate the failed access check and renew the owner's approval. |
| [Documentation only](examples/docs-only.json) | Explain that no rule applied. |

## Configure a GPT Action

1. Host [review.mjs](review.mjs) as an ES module in a Fetch-compatible worker runtime that invokes the default export's `fetch(request)`. Expose only `POST /review` over HTTPS. The module requires no credentials and makes no outbound requests. Use synthetic data for a public demo.
2. For private use, enforce authentication and rate limits at your gateway. Disable request body logging. Configure the same authentication method in the GPT's action settings. The example schema assumes an anonymous demo. See [OpenAI's production notes](https://developers.openai.com/api/docs/actions/production).
3. Replace `https://review.example.com` in [openapi.yaml](openapi.yaml) with the service origin. Import it in the GPT editor, copy the instructions in [SKILL.md](SKILL.md) and test the four examples. The operation requests confirmation before transmitting metadata. See the [setup guide](https://developers.openai.com/api/docs/actions/getting-started).
4. Check that each response matches the table. Review the policy with the repository owners before using real metadata. The local command works offline if metadata must stay on the machine.

## Input contract

Supply JSON with the following four fields. Unknown properties are rejected.

- `head` is the full lowercase revision ID, 40 or 64 hexadecimal characters. Use consistent substitutes for a sanitized sample.
- `changes` contains 1–50 records. Each has a unique `path` and a `status` of `added`, `modified`, `removed` or `renamed`. A rename also requires a different `previousPath`. Use repository-relative paths up to 240 characters with ASCII letters, digits, dots, underscores, @, plus signs, hyphens and single forward slashes between segments. Segments cannot end in dots.
- `checks` contains up to 40 repository-wide results, each with a `kind`, `revision` and `result`. Map project-specific names to the policy table before calling. Include only the latest result per job. Conflicting current results in a category resolve conservatively in the order fail, pending, pass. Older evidence only matters when current evidence is absent.
- `approvals` contains up to 100 pairs of `path` and `revision`. Include only verified approvals from the required owners. Paths must match a submitted path exactly. Empty arrays are valid for both evidence lists.

## Policy and limits

| Path, checked case insensitively | Evidence required |
| --- | --- |
| Ordinary code and unrecognized files | tests |
| GitHub workflows and actions, GitLab CI, Jenkinsfile | tests, workflow, owner |
| Recognized dependency manifests and lockfiles | tests, dependencies, owner |
| CODEOWNERS and selected access-control path components | tests, access, owner |
| Other Markdown, reStructuredText, README.txt, LICENSE.txt and NOTICE.txt files | None |

Rules combine. See `requirements()` for the exact lists. An approval is case-sensitive and specific to one side of a rename. A finding points to the input by zero-based change index and side, keeping paths and revision IDs out of the response.

This checklist relies on supplied evidence. It cannot verify identity, read code, establish code safety, enforce repository policy or authorize a merge. The handler stores no request data. A hosting provider may retain metadata. Use the offline mode when needed.

Invalid JSON returns HTTP 400, bodies over 65,536 bytes return 413, unsupported media types return 415 and invalid metadata returns 422. Split large change lists into batches, include the same head and relevant checks, and keep both sides of a rename in a single record. Track coverage across batches.
