"""Convert complete local GitHub Actions list-jobs responses to check history."""

import argparse
import json
import re
from datetime import datetime, timedelta
from pathlib import Path


def require(condition, message):
    if not condition:
        raise ValueError(message)


def unique_fields(pairs):
    data = dict(pairs)
    require(len(data) == len(pairs), "duplicate JSON key")
    return data


def timestamp(value):
    pattern = r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|[+-]\d\d:\d\d)"
    if isinstance(value, str) and re.fullmatch(pattern, value, re.ASCII):
        try:
            fmt = "%Y-%m-%dT%H:%M:%S" + (".%f" if "." in value else "") + "%z"
            return datetime.strptime(value, fmt)
        except ValueError:
            pass
    raise ValueError("expected a valid timestamp with a time zone")


def interval(item):
    require(item.get("status") == "completed" and
            item.get("conclusion") in ("success", "failure"),
            "selected job and checks must finish with success or failure")
    start = timestamp(item.get("started_at"))
    end = timestamp(item.get("completed_at"))
    require(end >= start, "negative duration")
    return start, end


def named_items(items):
    require(isinstance(items, list) and all(
        isinstance(i, dict) and isinstance(i.get("name"), str) and i["name"].strip()
        for i in items), "expected a list of named jobs or steps")
    return items


def extract(data, job_name, checks):
    require(isinstance(data, dict), "expected a list-jobs response")
    jobs = named_items(data.get("jobs"))
    require(type(data.get("total_count")) is int and data["total_count"] == len(jobs),
            "incomplete jobs list, include all pages in one response")
    matches = [j for j in jobs if j["name"] == job_name]
    require(len(matches) == 1, "expected exactly one matching job")
    job = matches[0]
    run_id = job.get("run_id")
    for entry in jobs:
        require(type(entry.get("run_id")) is int and entry["run_id"] == run_id > 0,
                "expected a single positive integer run_id")
        attempt = entry.get("run_attempt", 1)
        require(type(attempt) is int and attempt == 1, "use the first attempt only")

    start, end = interval(job)
    all_steps = named_items(job.get("steps"))
    positions = [i for i, step in enumerate(all_steps) if step["name"] in checks]
    steps = [all_steps[i] for i in positions]
    require(steps and [s["name"] for s in steps] == checks,
            "expected each selected check exactly once, in the supplied order")
    require(positions[-1] - positions[0] + 1 == len(checks),
            "select a contiguous block without intervening steps")
    durations, failed = [], []
    last_number, last_end = 0, start
    for step in steps:
        number = step.get("number")
        require(type(number) is int and number > last_number, "invalid step order")
        begin, finish = interval(step)
        require(last_end <= begin and finish <= end, "overlap or step outside job")
        ms, remainder = divmod(finish - begin, timedelta(milliseconds=1))
        require(not remainder, "check duration must be whole milliseconds")
        require(ms <= 86_400_000, "check duration exceeds 24 hours")
        durations.append(ms)
        if step["conclusion"] == "failure":
            failed.append(step["name"])
        last_number, last_end = number, finish
    return start, end, {"id": str(run_id), "ms": durations, "failed": failed}


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--job", required=True, action="append", help="one exact job name")
    parser.add_argument("--check", required=True, action="append", help="repeat in step order")
    parser.add_argument("files", type=Path, nargs="+", help="one file per run, oldest first")
    args = parser.parse_args()
    if len(args.job) != 1 or not args.job[0].strip():
        parser.error("supply exactly one nonblank job name")
    if len(args.files) > 5000:
        parser.error("supply at most 5000 files")
    if len(args.check) > 14:
        parser.error("supply at most 14 checks")
    if len(set(args.check)) != len(args.check) or not all(c.strip() for c in args.check):
        parser.error("check names must be unique and nonblank")

    runs, seen = [], set()
    previous_end = None
    for index, path in enumerate(args.files, 1):
        try:
            data = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_fields)
            start, end, run = extract(data, args.job[0], args.check)
            require(run["id"] not in seen, "duplicate run_id")
            require(previous_end is None or start >= previous_end,
                    "supply non-overlapping jobs oldest first")
        except (OSError, UnicodeError, json.JSONDecodeError, RecursionError):
            parser.error(f"input {index}: cannot read a complete UTF-8 JSON response")
        except ValueError as error:
            parser.error(f"input {index}: {error}")
        previous_end = end
        seen.add(run["id"])
        runs.append(run)
    print(json.dumps({"order": args.check, "needs": {}, "runs": runs}))


if __name__ == "__main__":
    main()
