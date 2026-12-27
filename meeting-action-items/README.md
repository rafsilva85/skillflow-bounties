# Meeting notes to action items

A meeting can assign a task, hand it to someone else and change its deadline. This self-hostable GPT Action returns one current draft with a separate source line for each field. Earlier revisions remain traceable. A late cancellation aimed at an old assignment goes to review.

## Responsibilities

The GPT reads the supplied notes and proposes events following [SKILL.md](SKILL.md). The Python service checks literal evidence, resolves version links and groups results. It does not call another model. A reviewer must confirm interpretation, pronouns, negations, alias choices and completeness. Nothing is persisted or sent to a task manager.

## Installation

1. In a Python 3.10+ virtual environment, run the following from this directory.

   ```sh
   python3 -m pip install -r requirements.txt
   python3 -B -m unittest discover -s tests -v
   ```

2. Serve the WSGI factory `meeting:create_app()` behind a production HTTPS gateway. Configure a high-entropy `MEETING_ACTION_TOKEN` of at least 32 printable ASCII characters without spaces through the host's secret manager. Restrict access, disable body logging, apply rate and size limits, and follow [OpenAI's production guidance](https://developers.openai.com/api/docs/actions/production). The included development server only listens on loopback.
3. Replace the reserved `https://minutes.example.invalid` URL in [openapi.json](openapi.json) with your approved domain. In the [GPT builder](https://developers.openai.com/api/docs/actions/getting-started), configure an API key with the Bearer scheme using the same secret. Keep the key out of instructions and meeting data. Install the instructions from SKILL.md and supply your deployment's privacy policy as applicable.
4. Check authorization to share the sanitized lines. The action requests confirmation before submission. Test with the synthetic inputs below before using real notes.

## Offline review

Run this from the skill directory to inspect the three fixtures without a server or credential.

```sh
python3 - <<'PY'
from pathlib import Path
import json
from meeting import reconcile
for path in sorted(Path("examples").glob("*.json")):
    draft = reconcile(json.loads(path.read_text(encoding="utf-8")))
    print(path.name, json.dumps(draft, indent=2, ensure_ascii=False))
PY
```

To exercise HTTP on a development machine, set a temporary `MEETING_ACTION_TOKEN` in the local process environment, run `python3 meeting.py` and use the same environment in the client shell. Stop the server after testing.

```sh
curl --fail --silent --show-error --max-time 5 \
  -H "Authorization: Bearer $MEETING_ACTION_TOKEN" \
  -H "Content-Type: application/json" \
  --data-binary @examples/handoff.json http://127.0.0.1:8787/review
```

## Examples

| Request | Expected draft |
| --- | --- |
| [Owner and deadline both change](examples/handoff.json) | Max on line 3 takes the task on line 2, now due next Wednesday on line 4. The venue question stays in review. |
| [A late cancellation in Chinese](examples/revisions.json) | 方晨 retains 核对发票 with the original deadline 周三前. The stale reference to 许林 is flagged. The separate room booking is closed. |
| [Completion and missing owner](examples/closeout.json) | The export is complete. The unassigned follow-up requires a decision. No open task is invented. |

## Contract

`POST /review` takes `lines` and `events` in one JSON object. Send a complete snapshot on each request. Use one-based line numbers, distinct IDs and chronological event order. For example, an assignment could be represented as follows.

```json
{
  "lines": ["Ravi will verify the export."],
  "events": [
    {"id":"check","line":1,"kind":"create","quote":"Ravi will verify the export.",
     "owner":"Ravi","task":"verify the export"}
  ]
}
```

Each quoted span must occur on the stated line. Changed owner, task and due fields must be substrings of that span. Matching is case-sensitive and guards against partial ASCII words. It does not perform natural-language inference, segmentation or calendar conversion.

| Kind | Required meaning |
| --- | --- |
| `create` | A new commitment with an explicit owner and task. Due date is optional. |
| `amend` | Identify the latest accepted event in `prior`. Include the changed fields. Omitted fields retain their value and evidence. |
| `done`, `cancel` | Close the current revision without changing its fields. |
| `suggest` | Keep an ambiguous proposal in review. |

Each open or closed item has a stable `root`, the `current` event ID and a chronological `history`. Look up accepted events in `evidence`. Review entries point to the source event and line. Unmatched fields, missing owners, unknown targets, stale updates and closed targets stay in review. A new assignment that repeats an open owner and task requires review even if its deadline differs. Distinct tasks on the same day remain separate.

Replaying the same ID and identical event is idempotent. Conflicting uses of an ID or out-of-order events reject the request. A correction requires resending the full snapshot. The service never fetches a transcript from a URL.

## Limits and tests

Each request accepts up to 160 lines and 100 events. Both the input and serialized result are capped at 64 KiB. If splitting is necessary, keep related events together and renumber the lines. The OpenAPI schema specifies field limits. HTTP 400 covers invalid structure, 401 authentication, 413 size and 415 unsupported media.

The tests cover both languages, field provenance, duplicate retries, out-of-order changes, closures, HTTP error handling and response schemas. Use `python3 -m openapi_spec_validator openapi.json` with the optional validator installed to check the API definition. Hosted GPT behavior still needs a separate test with the operator's domain.

MIT under the [repository license](https://github.com/rafsilva85/skillflow-bounties#license).
