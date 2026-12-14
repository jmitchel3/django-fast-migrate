# Django Fast Migrate

Use synthetic fixtures for public examples, benchmarks and bug reports.
Keep private application names, migration histories and traces out of the repository and release files.

## 0.0.4

- Keep PostgreSQL and SQLite rendering optimizations available when installed apps without migrations supply no models. Preserve their app labels in historical states.
- Keep a full registry for unmigrated models. Check both rendered and lazy states without forcing an extra render between restore steps.

## 0.0.3

- Prepare PostgreSQL rollback snapshots for nullable scalar column additions with only the affected models and outgoing dependencies. Validate intermediate states before issuing SQL.
- Rebuild the full registry once per eligible sequence of previously reversed PostgreSQL migrations. Preserve Django's per-migration transactions, progress callbacks, error handling and migration records.
- Render independent SQLite child tables without repeatedly reconstructing their siblings. Keep full registries for callbacks and callers.
- Compare complete round trips with Django, including retained branches, database isolation, fake migrations, observer visibility and failed writes. Delegate disconnected scalar histories to Django.

## 0.0.2

- Check the steps Django replays between the first and last saved rollback states. Validate the models inherited from earlier migrations before using the planner.
- Handle field and model renames, manager changes, ordinary Python mixins and database-only vector and trigram extensions.
- Follow outgoing dependencies to isolate table-local PostgreSQL operations during reversals and corresponding restores. Preserve full registries for data callbacks and unrelated forward migrations.
- Check schema, records, callback order, relation targets, rollback errors and transaction behavior against Django on disposable databases. Measure complete round trips separately from dependency traversal.

## 0.0.1

- Use a Rust extension to index model dependencies and calculate affected models while Django prepares rollback tests.
- Keep a Python reference implementation for parity checks and development.
- Keep historical snapshots isolated. Do not mutate previously rendered foreign keys when preparing the next state.
- Preserve the timing of invalid migration errors before any schema change. Check forward, reverse and reapply behavior against unmodified Django.
- Ship native wheels and a source distribution from version tags via GitHub Actions and PyPI Trusted Publishing.

## Further work

Measure cold database creation, warm rollback preparation, model rendering, SQL and end-to-end time independently. Expand supported operations only when negative controls and full PostgreSQL histories agree. Keep CI rollout and production migrations separate from package development.
