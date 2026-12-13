"""Measure graph planning and the complete Django reverse separately.

Run from a source checkout with the built wheel installed. Uses synthetic data
and isolated in-memory SQLite databases. No project database is used.
"""

import argparse
import gc
import statistics
import sys
from contextlib import nullcontext
from pathlib import Path
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from test_migrations import Planner, PythonPlanner, add, f, fast, m, move, pk, shape, trial  # noqa: E402


def graph(implementation, count, repetitions):
    keys = [("catalog", f"title_{i}") for i in range(count)]
    rows = [(k, keys[i - 1 : i] if i else []) for i, k in enumerate(keys)]
    start = perf_counter()
    index = implementation(rows)
    visits = 0
    for iteration in range(repetitions):
        key, refs = rows[iteration % count]
        visits += len(index.update(key, refs))
    elapsed = perf_counter() - start
    return visits, elapsed


def rollback(backend, count):
    with trial() as ex:
        add(ex, "catalog", "base", [m.CreateModel("Publisher", [pk()])])
        operations = []
        for i in range(count):
            operations.append(
                m.CreateModel(
                    f"Title{i}", [pk(), ("publisher", f.ForeignKey("catalog.Publisher", f.CASCADE))]
                )
            )
        add(ex, "catalog", "titles", operations, ("catalog", "base"))
        move(ex, [("catalog", "titles")])
        gc.collect()
        with fast.accelerated(backend=backend) if backend else nullcontext() as stats:
            start = perf_counter()
            move(ex, [("catalog", "base")])
            elapsed = perf_counter() - start
        if stats and not stats.reloads:
            raise RuntimeError("Expected the accelerated path")
        return shape(ex), elapsed


def compare(cases, rounds):
    samples = {key: [] for key in cases}
    reference = None
    for i in range(rounds):
        for name in list(cases) if i % 2 == 0 else reversed(cases):
            value, elapsed = cases[name]()
            if reference is None:
                reference = value
            if value != reference:
                raise RuntimeError(f"{name} returned a different result")
            samples[name].append(elapsed)
    for label, times in samples.items():
        print(
            label,
            "median",
            f"{statistics.median(times):.6f}s",
            "runs",
            [round(t, 5) for t in times],
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rounds", type=int, default=4)
    parser.add_argument("--models", type=int, default=40)
    args = parser.parse_args()
    if args.rounds < 1 or args.models < 1:
        parser.error("supply positive values")
    print("Dependency chain of 400 models, 2,000 updates")
    compare(
        {
            "python": lambda: graph(PythonPlanner, 400, 2000),
            "rust": lambda: graph(Planner, 400, 2000),
        },
        args.rounds,
    )
    print("SQLite reverse with", args.models, "models")
    compare(
        {
            (backend or "stock"): lambda backend=backend: rollback(backend, args.models)
            for backend in (None, "python", "rust")
        },
        args.rounds,
    )


if __name__ == "__main__":
    main()
