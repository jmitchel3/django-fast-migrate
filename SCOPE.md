# Django Fast Migrate

## 0.0.1

- Use a Rust extension to index model dependencies and calculate affected models while Django prepares rollback tests.
- Keep a Python reference implementation for parity checks and development.
- Keep historical snapshots isolated. Do not mutate previously rendered foreign keys when preparing the next state.
- Preserve the timing of invalid migration errors before any schema change. Check forward, reverse and reapply behavior against unmodified Django.
- Ship native wheels and a source distribution from version tags via GitHub Actions and PyPI Trusted Publishing.

## Further work

Measure cold database creation, warm rollback preparation, model rendering, SQL and end-to-end time independently. Expand supported operations only when negative controls and full PostgreSQL histories agree. Keep CI rollout and production migrations separate from package development.
