"""Measure graph planning and the complete Django reverse separately.

Run from a source checkout with the built wheel installed. Uses synthetic data
and isolated in-memory SQLite databases. With --postgres each trial creates
and drops a new PostgreSQL database using the configured PG* environment.
"""

import argparse
import gc
import statistics
import sys
from contextlib import nullcontext
from pathlib import Path
from time import perf_counter
from unittest.mock import patch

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


def postgres(backend, count):
    from django.db.migrations.state import ModelState
    from test_compatibility import database_shape, postgres_trial

    with postgres_trial() as ex:
        base = [m.CreateModel("Author", [pk()]), m.CreateModel("Note", [pk()])]
        base.extend(
            m.CreateModel(f"Reader{i}", [pk(), ("author", f.ForeignKey("notes.Author", f.CASCADE))])
            for i in range(count)
        )
        add(ex, "notes", "base", base)
        add(
            ex,
            "notes",
            "fields",
            [
                m.AddField("note", "owner", f.ForeignKey("notes.Author", f.CASCADE, null=True)),
                m.AddField("note", "body", f.TextField(null=True)),
                m.AddIndex("note", f.Index(fields=["body"], name="note_body_idx")),
            ],
            ("notes", "base"),
        )
        latest = [("notes", "fields")]
        move(ex, latest)
        before = database_shape(ex)
        render = ModelState.render
        renders = 0

        def count_render(model, apps):
            nonlocal renders
            renders += 1
            return render(model, apps)

        gc.collect()
        with (
            patch.object(ModelState, "render", count_render),
            fast.accelerated(backend=backend) if backend else nullcontext() as stats,
        ):
            start = perf_counter()
            move(ex, [("notes", "base")])
            reverse = perf_counter() - start
            middle = database_shape(ex)
            start = perf_counter()
            move(ex, latest)
            forward = perf_counter() - start
        if before != database_shape(ex):
            raise RuntimeError("Reapply changed the schema or migration records")
        if stats and (stats.schema_reversals, stats.schema_restores) != (1, 1):
            raise RuntimeError("Expected a projected reverse and restore")
        print(
            backend or "stock",
            "renders",
            renders,
            "reverse",
            round(reverse, 5),
            "restore",
            round(forward, 5),
        )
        return (middle, before), reverse + forward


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
    parser.add_argument("--postgres", action="store_true", help="also test PostgreSQL round trips")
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
    if args.postgres:
        print("PostgreSQL reverse and restore with", args.models, "related models")
        compare(
            {
                (backend or "stock"): lambda backend=backend: postgres(backend, args.models)
                for backend in (None, "python", "rust")
            },
            args.rounds,
        )


if __name__ == "__main__":
    main()
