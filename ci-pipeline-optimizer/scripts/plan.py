"""Compare bounded test matrices using serial JUnit timings. No network or CI writes."""

import argparse
from collections import defaultdict
from decimal import Decimal
from heapq import heapify, heapreplace
import json
from pathlib import Path
import re
from statistics import median
import sys
from xml.etree import ElementTree as ET


def check(condition, message):
    if not condition:
        raise ValueError(message)


def read(path, limit):
    with Path(path).open("rb") as stream:
        data = stream.read(limit + 1)
    check(len(data) <= limit, f"{path}: input exceeds {limit} bytes")
    return data.decode("utf-8-sig")


def filename(value):
    # Inventory entries may end up in test runner arguments. Accept literal
    # repository paths only. The workflow example passes them as an argv list.
    check(isinstance(value, str) and 0 < len(value) <= 512
          and not value.startswith(("-", "@", " "))
          and all(part not in ("", ".", "..") for part in value.split("/"))
          and not re.search(r'[\x00-\x1f\x7f\\:*?"<>|]', value)
          and all(ch.isprintable() for ch in value), "invalid relative file path")
    return value


def seconds(value):
    check(isinstance(value, str) and
          re.fullmatch(r"(?:[0-9]{1,9}(?:\.[0-9]{0,9})?|\.[0-9]{1,9})", value),
          "seconds must be nonnegative decimals with up to nine fractional digits")
    return Decimal(value)


def report(path):
    text = read(path, 8 * 1024 * 1024)
    check("<!DOCTYPE" not in text and "<!ENTITY" not in text and "\x00" not in text,
          "expected UTF-8 XML without DTDs or entities")
    root = ET.fromstring(text)
    def local(element):
        return element.tag.rsplit("}", 1)[-1]

    check(local(root) in ("testsuite", "testsuites"), "expected JUnit report")
    totals = defaultdict(Decimal)
    for case in root.iter():
        if local(case) in ("testsuites", "testsuite"):
            for attr in ("failures", "errors"):
                check(seconds(case.get(attr, "0")) == 0, "use successful reports only")
        check(local(case) not in ("failure", "error"), "use successful reports only")
        if local(case) != "testcase":
            continue
        if any(local(child) == "skipped" for child in case):
            continue
        check(case.get("file") and case.get("time"),
              "each executed testcase needs file and time (pytest: -o junit_family=xunit1)")
        totals[filename(case.get("file"))] += seconds(case.get("time"))
    check(totals, "report contains no executed testcases")
    return totals


def estimates(inventory, paths):
    check(isinstance(inventory, list) and 0 < len(inventory) <= 10000,
          "inventory must list between 1 and 10000 test files")
    samples = {filename(item): [] for item in inventory}
    check(len(samples) == len(inventory), "duplicate inventory entry")
    check(1 <= len(paths) <= 30, "provide between 1 and 30 reports")
    check(len({Path(p).resolve() for p in paths}) == len(paths), "repeated report path")
    for path in paths:
        for name, elapsed in report(path).items():
            if name in samples:
                samples[name].append(elapsed)
    known = {name: median(values) for name, values in samples.items() if values}
    check(known and any(known.values()), "no positive timings for the current inventory")
    fallback = median(known.values())
    unseen = sorted(samples.keys() - known.keys())
    weights = {name: known.get(name, fallback) for name in samples}
    return weights, unseen, fallback


def distribute(ordered, workers):
    """Longest processing time first, with a file-count tie break for zeroes."""
    bins = [(Decimal(0), 0, i) for i in range(workers)]
    heapify(bins)
    groups = [[] for _ in bins]
    for name, duration in ordered:
        load, count, i = bins[0]
        groups[i].append(name)
        heapreplace(bins, (load + duration, count + 1, i))
    return groups, [load for load, _, i in sorted(bins, key=lambda b: b[2])]


def plan(weights, workers, setup, gate, extra_budget, min_saving):
    check(1 <= workers <= 64, "worker limit must be between 1 and 64")
    ordered = sorted(weights.items(), key=lambda item: (-item[1], item[0]))
    total = sum(weights.values())
    baseline = max(total + setup, gate)
    options = []
    best, best_groups = None, None
    for n in range(1, min(len(weights), workers) + 1):
        groups, loads = distribute(ordered, n)
        elapsed = max(max(loads) + setup, gate)
        saved = baseline - elapsed
        extra = (n - 1) * setup
        reasons = []
        if extra > extra_budget:
            reasons.append("runner_budget")
        if n > 1 and saved < min_saving:
            reasons.append("minimum_saving")
        option = {
            "workers": n,
            "elapsed_seconds": elapsed,
            "saved_seconds": saved,
            "runner_seconds": total + n * setup,
            "extra_runner_seconds": extra,
            "shard_seconds": [load + setup for load in loads],
            "excluded_by": reasons,
        }
        options.append(option)
        if not reasons and (best is None or elapsed < best["elapsed_seconds"]):
            best, best_groups = option, groups
    return {
        "baseline": options[0],
        "selected": best,
        "options": options,
        "matrix": {"include": [{"shard": i, "files": group}
                               for i, group in enumerate(best_groups)]},
        "longest_file": ordered[0][0],
        "lower_bound_seconds": max(ordered[0][1] + setup, gate),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--files", required=True, help="JSON array of current test file paths")
    parser.add_argument("--workers", type=int, required=True, help="available parallel slots")
    parser.add_argument("--setup", type=seconds, required=True, help="startup seconds per runner")
    parser.add_argument("--extra-budget", type=seconds, required=True,
                        help="additional runner seconds allowed over the serial baseline")
    parser.add_argument("--gate", type=seconds, default=Decimal(0),
                        help="duration of an independent job required to finish")
    parser.add_argument("--min-saving", type=seconds, default=Decimal(0),
                        help="minimum elapsed seconds saved before splitting")
    parser.add_argument("--matrix-only", action="store_true", help="print just the include matrix")
    parser.add_argument("reports", nargs="+", help="one XML report per complete serial run")
    args = parser.parse_args()
    try:
        files = json.loads(read(args.files, 1024 * 1024))
        weights, unseen, fallback = estimates(files, args.reports)
        result = plan(weights, args.workers, args.setup, args.gate, args.extra_budget, args.min_saving)
        result.update(unseen=unseen, fallback_seconds=fallback, file_seconds=weights)
        output = result["matrix"] if args.matrix_only else result
        print(json.dumps(output, default=float, sort_keys=True, separators=(",", ":")))
    except (ValueError, OSError, ET.ParseError, RecursionError) as exc:
        print(f"Cannot plan shards: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
