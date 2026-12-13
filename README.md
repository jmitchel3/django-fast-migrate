# django-fast-migrate

An experimental Rust dependency planner for Django 5.2 migration tests.

The first release targets the cost of reconstructing historical models during a rollback. Django retains control of migration order, schema operations and application code. Enable it only in an isolated test environment.

See [the scope](SCOPE.md) and [upstream attribution](NOTICE).
