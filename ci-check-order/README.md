# CI check order

Which check should run first when lint and formatting usually fail together? This Manus skill uses complete runs to answer that question. It ranks orders by how soon the first failure would have been visible, then tests one candidate on a later window. You can reject an order that delays even one failure beyond a chosen limit.

## Try it

Use Python 3.9+ in this directory. The scripts need only the standard library. For Manus, import the folder containing [SKILL.md](SKILL.md) and the Python files together. Ask “Which checks should run first in this history? Reserve the last four runs and show me the worst regression.”

| Example using synthetic data | Expected decision |
| --- | --- |
| `python3 replay.py history.json --holdout 4` | Trial **format → types → build → unit → lint** |
| `python3 replay.py history.json --holdout 4 --max-delay-ms 5000` | Keep the current order. Run 10 would report 6 s later. |
| `python3 replay.py history.json --holdout 1` | Keep the current order. The newest run passed. |

The first command learns from runs 01–07. Lint and format failed together three times. Format takes two seconds and catches every one of those failures. Moving lint ahead of types would delay a different group of failures.

| Held-out run | Failed checks | Current feedback | Candidate feedback |
| --- | --- | ---: | ---: |
| 08 | lint, format | 23 s | 2 s |
| 09 | types | 29 s | 6 s |
| 10 | unit | 20 s | 26 s |
| 11 | none | 29 s to finish | 29 s to finish |

Across three failed runs, the sum drops from 72 s to 34 s. The mean improvement is 12.67 s per failure. Run 10 is a real tradeoff in this example. All five checks remain in the plan and build still precedes unit.

## Bring a history

Use [history.json](history.json) as a template. Include only fields shown there.

- `order` lists 1–14 distinct check names in their current serial order.
- `needs` maps checks to lists of prerequisites. Each prerequisite must appear earlier in the current order. Use an empty object only for independent checks.
- `runs` contains 2–5,000 complete runs, oldest first. Each has a unique string `id`, one integer duration in `ms` per check in the original order (0–86,400,000) and a `failed` array of every failed check. An empty array means all passed.

Use a comparable workflow, hardware and data set. Missing results after an early exit make alternative orders unknowable. Collect a complete window, including failed runs, before fitting. Dropping incomplete failures biases the sample.

### Optional GitHub Actions import

Start with local [list jobs for a workflow run](https://docs.github.com/en/rest/actions/workflow-jobs#list-jobs-for-a-workflow-run) JSON responses, one complete response per run. Use the first attempts, oldest first. Select one uniquely named job and a contiguous sequence of movable steps in execution order.

```sh
python3 from_actions.py --job verify --check build --check lint --check unit old.json middle.json new.json
```

Inspect the JSON on stdout. Set `needs` to match the actual dependencies, for example `{"unit":["build"]}`. Save as a new history file and use that file in place of `history.json`. The converter cannot infer dependencies or detect a retry if the export omits `run_attempt`. It requires non-overlapping job windows, complete job lists, and completed steps with unambiguous success or failure. Timestamp rounding can make short checks appear instantaneous. Prefer higher precision source timings if the order hinges on subsecond differences. Run IDs and selected step names appear in output, so keep real histories local.

## How to read the result

`--holdout N` reserves the last N rows. Choose N before fitting and leave at least one older row. A trial requires a strict improvement on held-out failures. The optional `--max-delay-ms` vetoes a trial if any individual held-out failure is delayed by more than the limit. Only `recommended` incorporates the veto. Per-failure evidence is in `holdout.failed_runs`. Positive savings mean earlier feedback.

For a set of checks still to run, the next check adds its duration only on runs where every failure lies in that set. The optimizer sums those durations over subsets, then uses dynamic programming to choose the cheapest feasible next check at each state. Ties prefer the original order lexicographically. This handles co-occurring failures and varying durations. Passing runs add the same total to every order and are excluded from failure metrics. With n checks and r runs, work is O(nr + n² 2ⁿ) and storage is O(nr + n 2ⁿ).

This model excludes queues, parallel work, gaps between steps and order-dependent cache effects. Treat a trial as a hypothesis, especially on a small sample. Compare time to the first reported failure in a fresh window, check that all results are still collected, and revert the order if important failures move too late. The tool only reads local files and prints JSON.

## Verify

Run `python3 -B -m unittest discover -v` here. Tests compare the optimizer with exhaustive enumeration on 120 seeded histories and exercise input validation, held-out regressions and the GitHub Actions adapter.
