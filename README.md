# django-fast-migrate

An experimental Rust dependency planner for Django 5.2 migration tests.
It targets the work Django does to reconstruct historical models **before a rollback**.
Django still executes migrations, SQL, data callbacks and reverse operations.

## Try it in a disposable test database

Install a wheel for your platform from the [GitHub release](https://github.com/jmitchel3/django-fast-migrate/releases/tag/v0.0.1).
To build from a checkout, install Rust and run `python -m pip install .` in a virtual environment.
The package requires CPython 3.10 or newer and Django 5.2.

Importing the package leaves Django unchanged. In a migration test with a configured
test database, wrap an existing reverse migration. Substitute your app and target
for the example below.

```python
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django_fast_migrate import accelerated

with accelerated() as stats:
    MigrationExecutor(connection).migrate([("library", "0001_initial")])

print(stats)
```

Rust is the default. The planner indexes model relations, updates the graph as
migration operations change models, and finds dependent models to reload.
Each saved rollback state has its own rendered registry. Django retains control
of validation, database operations and migration order.

- Check `stats.reloads` to confirm the optimized path ran. `stats.fallbacks` counts plans delegated to Django.
- Use `accelerated(backend="python")` for comparison. Run without the context for the Django baseline.
- For an entire isolated test process, call `install()` and clean up with `uninstall()`. Set `DJANGO_FAST_MIGRATE_DISABLE=1` before activation to disable it.

## Limits

Version 0.0.1 uses private Django APIs. Use it only in test processes with disposable
databases. Compare results with stock Django on your own migration history before
enabling it in CI. A forward-only migration run gets no acceleration.
The planner supports SQLite and PostgreSQL. It checks the applied steps from
the first through the last rollback snapshot, including any retained steps in
between. Django builds the earlier state. The planner checks its models before
reusing that state and ignores future, unapplied operations.

The development version supports field and model renames, manager changes,
plain Python mixins before `models.Model` and the database-only
`TrigramExtension` and `VectorExtension` operations. The extension packages
are optional. Django handles fake rollbacks, unknown operations in the
rendered interval, proxy models and multi-table inheritance.
The hooks are process-wide while installed, so keep
other migration runners out of that process.

## Verify and benchmark

From a checkout with the package installed, run the following.

```sh
cargo test --locked
python -m unittest discover -s tests -v
python benchmarks/compare.py --rounds 4 --models 40
```

The benchmark reports graph updates and a complete SQLite rollback separately.
It checks results before comparing elapsed times. Graph speed alone does not
predict total test time.

The Linux source-distribution job also runs PostgreSQL parity and failure tests.
For a local run, install `psycopg[binary]` and `pgvector` and set
`DFM_TEST_POSTGRES=1`, `PGHOST`, `PGPORT`, `PGUSER` and, if needed,
`PGPASSWORD` in a disposable PostgreSQL environment. The test role must be
able to create databases and install the vector and pg_trgm extensions.
Each trial creates and drops its own randomly named database.

## Releases

A version tag such as `v0.0.1` runs tests and creates a GitHub release containing
five native wheels, a source archive and SHA-256 checksums.
The PyPI Trusted Publisher uses `jmitchel3/django-fast-migrate`, workflow
`workflow.yaml` and environment `pypi`. To publish an existing release, dispatch
that workflow **at its tag** with `publish=true`. Setting the repository variable
`PYPI_AUTO_PUBLISH=true` opts future tags into publishing after a successful release.

## Credits

This package adapts dependency tracking ideas and code from
[django-fastmig](https://github.com/viktor2097/django-fastmig) by Viktor Johansson.
See the [notice](https://github.com/jmitchel3/django-fast-migrate/blob/main/NOTICE),
[BSD 3-Clause license](https://github.com/jmitchel3/django-fast-migrate/blob/main/LICENSE)
and [scope](https://github.com/jmitchel3/django-fast-migrate/blob/main/SCOPE.md).
