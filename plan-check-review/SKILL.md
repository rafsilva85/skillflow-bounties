# Review Terraform plan checks

## Description

Use this skill when someone asks which Terraform precondition or postcondition
needs attention, whether a result is pending, or which change row matches a
failing instance. It works with a local MCP stdio client such as Claude Desktop
or Cursor. The operator chooses one saved JSON plan at startup.

## Usage

Call `review_plan_checks` with an empty object. Read the plan flags first.
For an errored plan, describe the rows as partial evidence. Treat a false
complete flag as incomplete and a missing flag as unavailable. Never approve
a deployment from this report. If checks are absent, say that no check data
was supplied.

Use the object and instance totals separately. Fetch each remaining page
with `page_number` from 2 through `pages`. Quote zero-based check, instance
and change indices so the operator can locate them in the same export. Cite
a replacement action only when the match is current. An ambiguous match
means more than one candidate. Do not guess from row order.

Keep failure messages, resource names and plan contents on the operator's
machine. The only tool input is a page number. For a different plan, ask the
operator to restart the local server with the new file.

## Examples

1. **Which copy failed?** With `examples/replacement.json`, check 0 has one
   passing and one failing instance. Instance 1 matches change row 2. A
   deposed object shares its address. Report the destroy-then-create order
   and the errored plan without treating the old deletion as the live action.
2. **Did the receipt fail validation?** With `examples/pending.json`, the
   condition is unknown at plan time. Report one pending evaluation and
   zero failed evaluations. The change is a create.
3. **No instances, so all clear?** With `examples/blocked.json`, the group
   itself errored. Point the operator to check 0 and explain why there is
   no instance index to inspect.

## Contributing

Use synthetic data for regression cases. Run the unit and MCP tests described
in README.md and check that no input strings reach the report. This skill
follows the repository's MIT license.
