# CI pipeline optimizer for Manus

Use the inventory of tests in the **current** revision and previous runs to compare matrix sizes. A split can reduce time on the critical path while consuming more runner time. This skill reports both numbers and keeps a serial option in every comparison.

## Installation

Import this folder or a ZIP with [SKILL.md](SKILL.md) at the root into [Manus Skills](https://help.manus.im/en/articles/14753565-how-to-share-and-use-skills-in-manus). The CLI also works directly with Python 3.9+ and the standard library. No provider account, token or network access is required. Run commands below from this directory.

## Inputs

- Supply `--files` with a JSON array of unique literal paths, relative to the repository root, for test files that can run independently. Build the inventory from the current revision using the project's test discovery rules. Verify coverage against a serial run. The planner never discovers files from historical reports.
- Pass one complete JUnit XML per comparable serial run. Each executed `testcase` needs a `file` matching the inventory and a nonnegative `time` in seconds. Pytest's [xunit1 format](https://docs.pytest.org/en/latest/reference/reference.html#confval-junit_family) includes the file attribute. For example, collect a report with `python3 -m pytest -o junit_family=xunit1 --junitxml=history.xml`. Avoid mixing partial, retried or cancelled runs with successful baselines.
- Set `--workers` to the number of test runners available concurrently. Use `--setup` for per-worker startup time including checkout, installation and other fixed work. Use `--extra-budget` to bound additional runner seconds beyond the one-worker plan. These are seconds of work, separate from provider-specific billing increments.
- Optional `--gate` is the duration of a separate required job that starts at the same time on independent capacity. Optional `--min-saving` sets the smallest acceptable reduction in elapsed seconds compared with one worker. Both default to zero.

## Examples

The sample has five files with durations of 12, 10, 7, 4 and 1 seconds. The shared startup assumption is five seconds per runner. These files are illustrative names in synthetic reports.

### 1. Minimize time under a runner budget

```sh
python3 scripts/plan.py --files examples/files.json --workers 3 --setup 5 \
  --extra-budget 10 --min-saving 2 examples/timings.xml
```

| Workers | Elapsed seconds | Runner seconds | Seconds saved |
| ---: | ---: | ---: | ---: |
| 1 | 39 | 39 | 0 |
| 2 | 22 | 44 | 17 |
| 3 | 17 | 49 | 22 |

The selected groups are A, B with E, and C with D. A file stays together even when it contains multiple test cases.

### 2. Limit the extra work

```sh
python3 scripts/plan.py --files examples/files.json --workers 3 --setup 5 \
  --extra-budget 5 --matrix-only examples/timings.xml
```

The third runner exceeds the budget. Both selected shards take 22 seconds including startup. Matrix entries contain a zero-based shard index and a file array.

### 3. Account for a longer prerequisite

```sh
python3 scripts/plan.py --files examples/files.json --workers 3 --setup 5 \
  --extra-budget 10 --gate 45 examples/timings.xml
```

Every option finishes at 45 seconds. One runner minimizes total work. With a 24-second gate, two and three workers tie at 24 seconds and two win.

## How the estimate works

Reports with failures or errors are rejected. Confirm completeness and coverage separately. Some producers include subtests in suite counters without giving each subtest a separate timing element, so a suite's declared count is not a reliable measure of timing coverage.

1. Sum executed case times per file within each report. Ignore skipped cases and files outside the inventory. Take each file's median across observed runs. For files without history, use the median of known file estimates and list them under `unseen`. Check this assumption before rollout.
2. For each allowed worker count, assign the longest remaining file to the least loaded worker. Ties are deterministic. Each inventory item appears once, including zero-duration files.
3. Add setup to each shard. Elapsed time is the larger of the slowest shard and the gate. Runner time is the sum of shard times. Exclude options that violate the additional runner budget or minimum saving. Select the fastest remaining option and prefer fewer workers on ties.

This is a scheduling heuristic. Fixtures shared across files, queues, resource contention and cache behavior may shift the result. `lower_bound_seconds` is a bound from the longest file plus setup and the independent gate. A single dominant file may leave little room for improvement.

## Matrix handoff

Review the full report before using `--matrix-only`. A GitHub Actions planning job can expose its single-line matrix JSON as a job output and a dependent job can use [a matrix defined by the output](https://docs.github.com/en/actions/how-tos/write-workflows/choose-what-workflows-do/run-job-variations). Keep the worker count within available slots. Use an artifact with file lists and a smaller matrix of IDs if the result exceeds provider limits.

After checkout and test environment setup, pass the selected list through an environment variable instead of interpolating file names into shell commands. This example consumes an entry of a reviewed matrix.

```yaml
- name: Test this shard
  env:
    SHARD_FILES: ${{ toJSON(matrix.files) }}
  shell: python
  run: |
    import json, os, subprocess, sys
    paths = json.loads(os.environ["SHARD_FILES"])
    subprocess.run([sys.executable, "-m", "pytest", "--", *paths], check=True)
```

## Limits and verification

The CLI reads UTF-8 files. It accepts up to 30 reports of 8 MiB each, a 1 MiB inventory of up to 10,000 files and up to 64 workers. Reports with DTDs, invalid timings or missing executed case attributes fail with exit 2. Duplicate inventory entries, a lack of positive matching timings and ambiguous relative paths also stop planning. No workflow is edited or dispatched.

```sh
python3 -B -m unittest discover -s tests -v
```

The tests include subprocess checks of the CLI and 256 four-file schedules, including zero-weight ties. Verify changes with comparable trial runs before promoting a new matrix.

MIT under the [bounty repository's license](https://github.com/rafsilva85/skillflow-bounties#license).
