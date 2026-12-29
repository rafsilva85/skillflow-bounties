"""Estimate CI critical paths for a dependency DAG with unrestricted workers."""

from graphlib import TopologicalSorter
from math import isfinite


def analyze(jobs: dict[str, dict]) -> dict:
    """Compare each 50% speedup against the entire pipeline, including tied paths."""
    graph = {name: j.get("needs", []) for name, j in jobs.items()}
    order = list(TopologicalSorter(graph).static_order())
    if any(n not in jobs for n in order):
        raise ValueError("Missing dependency")
    durations = {n: j["seconds"] for n, j in jobs.items()}
    if any(not isfinite(v) or v < 0 for v in durations.values()):
        raise ValueError("Expected finite, nonnegative seconds")

    def duration(speedup=None):
        finishes = {}
        for n in order:
            start = max((finishes[d] for d in graph[n]), default=0)
            finishes[n] = start + durations[n] * (0.5 if n == speedup else 1)
        return max(finishes.values(), default=0)

    baseline = duration()
    gains = {n: baseline - duration(n) for n in order}
    return {
        "wall_seconds": baseline,
        "saving_if_halved": gains,
        "prioritize": sorted(
            (n for n in order if gains[n] > 0), key=lambda n: (-gains[n], n)
        ),
    }
