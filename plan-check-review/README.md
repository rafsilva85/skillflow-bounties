# Terraform plan check review

A deployment reviewer sees a failed condition on a resource with 100 instances.
Which instance failed, and what was Terraform planning to do with it?
This local MCP server returns row numbers that the operator can inspect in the
original export. The client can use them without seeing resource names, map
keys, check messages or attribute values.

## Try the command line

Use Python 3.10 or newer. These examples need only the standard library.
Run from this directory. The examples are synthetic, shortened plan excerpts.

| Command | What to look for |
| --- | --- |
| `python review.py examples/replacement.json --print` | Check 0, instance 1 failed. Current change 2 would destroy then create. Row 1 is a deposed object at the same address. The plan errored. |
| `python review.py examples/pending.json --print` | The new resource has an unknown result. Its ID is unavailable during planning. |
| `python review.py examples/blocked.json --print` | Evaluation errored before instance results were available. The group remains visible with a null instance. |

The CLI prints the full report. A successful exit means the review completed,
even for a plan with failed checks. Invalid inputs exit with code 2.

## Run over MCP

Create a virtual environment, install the dependency and run the tests.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m unittest -v
```

Configure a local stdio client such as Claude Desktop with absolute paths.
The first argument identifies the script and the second selects one export.

```json
{
  "mcpServers": {
    "plan-review": {
      "command": "/absolute/path/plan-check-review/.venv/bin/python",
      "args": [
        "/absolute/path/plan-check-review/review.py",
        "/absolute/path/plan-check-review/examples/replacement.json"
      ]
    }
  }
}
```

Call `review_plan_checks` with `{}` for page 1. Each page contains up to 20
findings, global totals and the number of pages. Request later pages with
`{"page_number": 2}`. Restart the process to review a different export.
Only the redacted report remains in the server's application state after
loading. The server has no provider integration or network listener.

## Reproduce an unknown result with Terraform

Optional. Use a fresh working copy of [the example](examples/pending/main.tf)
with Terraform 1.8 or newer, before applying anything. It uses the built-in
terraform_data resource. This example requires no cloud account.

```sh
terraform -chdir=examples/pending init -backend=false
terraform -chdir=examples/pending plan -out=preview.tfplan
terraform -chdir=examples/pending show -json preview.tfplan > preview.json
python review.py preview.json --print
```

Keep real plans and exports private. The JSON can contain cleartext values,
including sensitive inputs. Never commit them or paste them into a chat.
Share the derived counts only with authorized reviewers.

## Read the report

- All row indices are zero-based. For the first example, inspect
  `checks[0].instances[1]` and `resource_changes[2]` locally.
- Object totals describe aggregate checks. Instance totals describe individual
  evaluations. Adding them would count the same failure twice.
- Only a resource instance with an exact display-address match can acquire
  an action. The tool counts deposed rows separately, skips them for matching
  and flags multiple current rows as ambiguous. Non-resource checks, missing
  addresses and absent matches remain visible. An association does not prove
  that a particular change caused a condition to fail.
- Replacement order, a fixed reason label and the number of replacement paths
  provide context. Path elements are withheld. A missing reason or an unfamiliar
  reason gives `unspecified`. A missing list of paths counts as zero reported.
- Check all three flags. An errored plan may contain partial changes. A null
  flag means the producer omitted it. Missing checks, no failures and even
  passing checks cannot establish that a deployment should proceed.

The reader handles the [Terraform JSON plan format](https://developer.hashicorp.com/terraform/internals/json-format)
with format major version 1. Checks are experimental. Unknown actions and
statuses are reported as `unrecognized`. The tool validates the fields it
uses, rejects duplicate JSON keys and accepts one local UTF-8 file of up to
32 MiB. It does not evaluate HCL, compute dependency graphs or run Terraform.
