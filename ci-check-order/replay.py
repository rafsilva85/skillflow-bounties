"""Choose a serial check order on past runs and replay it on newer runs."""
import argparse
import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path


@dataclass(frozen=True)
class Run:
    id: str
    ms: tuple
    failed: int  # Bit i represents check i in the original order.


def unique_object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate JSON key")
    return obj


def parse(data):
    if not isinstance(data, dict) or set(data) != {"order", "needs", "runs"}:
        raise ValueError("expected order, needs and runs")
    names, needs, rows = data["order"], data["needs"], data["runs"]
    if (not isinstance(names, list) or not 1 <= len(names) <= 14
            or any(not isinstance(n, str) or not n.strip() for n in names)
            or len(set(names)) != len(names)):
        raise ValueError("order must list 1 to 14 distinct, nonblank check names")
    bits = {name: 1 << i for i, name in enumerate(names)}

    def mask(items):
        if (not isinstance(items, list)
                or any(not isinstance(x, str) or x not in bits for x in items)
                or len(set(items)) != len(items)):
            raise ValueError("expected a list of unique, known checks")
        return sum(bits[x] for x in items)

    if not isinstance(needs, dict) or not needs.keys() <= bits.keys():
        raise ValueError("needs must map known checks to prerequisites")
    required = [mask(needs.get(n, [])) for n in names]
    if any(req >= 1 << i for i, req in enumerate(required)):
        raise ValueError("every prerequisite must appear earlier in order")
    if not isinstance(rows, list) or not 2 <= len(rows) <= 5000:
        raise ValueError("expected 2 to 5000 complete runs, oldest first")
    runs, seen = [], set()
    for i, row in enumerate(rows, 1):
        if not isinstance(row, dict) or set(row) != {"id", "ms", "failed"}:
            raise ValueError(f"run {i} needs id, ms and failed")
        key, ms = row["id"], row["ms"]
        if not isinstance(key, str) or not key.strip() or key in seen:
            raise ValueError(f"run {i} needs a unique, nonblank string id")
        seen.add(key)
        if (not isinstance(ms, list) or len(ms) != len(names)
                or any(type(t) is not int or not 0 <= t <= 86_400_000 for t in ms)):
            raise ValueError(f"run {i} needs one integer duration (0..86400000 ms) per check")
        runs.append(Run(key, tuple(ms), mask(row["failed"])))
    return names, required, runs


def best_order(required, runs):
    """Exact minimum total time to first failure, with stable tie breaking."""
    n = len(required)
    size = 1 << n
    full = size - 1

    # costs[i][mask] sums i's durations for runs whose failures are
    # a subset of mask. A run only adds time until its first failure.
    costs = []
    for i in range(n):
        sums = [0] * size
        for run in runs:
            sums[run.failed] += run.ms[i]
        for j in range(n):
            bit = 1 << j
            for start in range(bit, size, 2 * bit):
                for idx in range(start, start + bit):
                    sums[idx] += sums[idx - bit]
        costs.append(sums)

    @lru_cache(None)
    def solve(remaining):
        if not remaining:
            return 0, ()
        choices = []
        for i, req in enumerate(required):
            bit = 1 << i
            if remaining & bit and not remaining & req:
                tail_cost, tail = solve(remaining ^ bit)
                choices.append((costs[i][remaining] + tail_cost, (i,) + tail))
        return min(choices)

    return solve(full)[1]


def feedback(run, order):
    total = 0
    for i in order:
        total += run.ms[i]
        if run.failed & (1 << i):
            break
    return total


def compare(runs, current, candidate):
    rows = []
    for run in runs:
        if run.failed:
            before, after = feedback(run, current), feedback(run, candidate)
            rows.append(dict(id=run.id, before_ms=before, after_ms=after, saved_ms=before - after))
    savings = [row["saved_ms"] for row in rows]
    return dict(
        runs=len(runs), failures=len(rows), passing=len(runs) - len(rows),
        faster=sum(s > 0 for s in savings), slower=sum(s < 0 for s in savings),
        total_before_ms=sum(row["before_ms"] for row in rows),
        total_after_ms=sum(row["after_ms"] for row in rows),
        mean_saved_ms=round(sum(savings) / len(rows), 2) if rows else None,
        worst_delay_ms=max([0] + [-s for s in savings]),
        failed_runs=rows,
    )


def analyze(data, holdout, max_delay_ms=None):
    names, required, runs = parse(data)
    if type(holdout) is not int or not 0 < holdout < len(runs):
        raise ValueError("holdout must leave at least one training run and one test run")
    if max_delay_ms is not None and (type(max_delay_ms) is not int or max_delay_ms < 0):
        raise ValueError("max delay must be a nonnegative integer")
    train, test = runs[:-holdout], runs[-holdout:]
    current = tuple(range(len(names)))
    candidate = best_order(required, train)
    training = compare(train, current, candidate)
    training.pop("failed_runs")
    validation = compare(test, current, candidate)
    if not training["failures"]:
        reason = "no training failures"
    elif current == candidate:
        reason = "current order is optimal on training data"
    elif not validation["failures"]:
        reason = "no held-out failures"
    elif validation["total_after_ms"] >= validation["total_before_ms"]:
        reason = "no held-out improvement"
    elif max_delay_ms is not None and validation["worst_delay_ms"] > max_delay_ms:
        reason = "held-out delay exceeds limit"
    else:
        reason = None
    proposal = [names[i] for i in candidate]
    return dict(decision="keep" if reason else "trial", reason=reason,
                current=names, candidate=proposal, recommended=names if reason else proposal,
                max_delay_ms=max_delay_ms, training=training, holdout=validation)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("history", type=Path, help="JSON with order, needs and complete runs")
    parser.add_argument("--holdout", required=True, type=int, help="reserve the newest N runs")
    parser.add_argument("--max-delay-ms", type=int, help="veto if any test failure slips by more")
    args = parser.parse_args()
    try:
        data = json.loads(args.history.read_text(encoding="utf-8"), object_pairs_hook=unique_object)
        report = analyze(data, args.holdout, args.max_delay_ms)
    except (ValueError, OSError, RecursionError) as exc:
        parser.error(str(exc))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
