"""Small isolated Django states for table-local PostgreSQL schema operations."""

from django.conf import settings
from django.db import migrations, models
from django.db.migrations.state import ProjectState, StateApps
from django.db.models.signals import class_prepared

from ._planner import edges, field_edges

# These PostgreSQL operations need the named models and their outgoing
# relations, never all incoming references. In particular, don't use this for
# AlterField (can rewrite referencing columns), arbitrary SQL or data callbacks.
_LOCAL = frozenset(
    {
        migrations.CreateModel,
        migrations.AddField,
        migrations.AddIndex,
        migrations.RemoveIndex,
        migrations.AddConstraint,
        migrations.RemoveConstraint,
    }
)


def _builtin(obj):
    return type(obj).__module__.startswith(("django.db.models.", "django.contrib.postgres."))


def _local_options(options):
    return all(
        _builtin(obj) for name in ("indexes", "constraints") for obj in options.get(name, ())
    )


def _requirements(migration):
    """Find every table used by this migration, including newly introduced FKs."""
    tables = set()
    created = set()
    dependencies = set()
    for op in migration.operations:
        if type(op) not in _LOCAL or any(
            method in vars(op)
            for method in ("state_forwards", "database_forwards", "database_backwards")
        ):
            return None
        if isinstance(op, migrations.CreateModel):
            if op.bases != (models.Model,) or op.managers or not _local_options(op.options):
                return None
            name = op.name_lower
            created.add((migration.app_label, name))
            fields = [field for _, field in op.fields]
        else:
            name = op.model_name_lower
            fields = [op.field] if isinstance(op, migrations.AddField) else []
        if not all(map(_builtin, fields)):
            return None
        if isinstance(op, migrations.AddConstraint) and not _builtin(op.constraint):
            return None
        if isinstance(op, migrations.AddIndex) and not _builtin(op.index):
            return None
        tables.add((migration.app_label, name))
        dependencies.update(field_edges(migration.app_label, name, fields))
    return tables, created, dependencies


def schema_state(connection, migration, state, planner):
    """Keep partial registries private to one call of Django's apply/unapply."""
    if connection.vendor != "postgresql":
        return None
    from django.db.backends.postgresql.schema import DatabaseSchemaEditor

    if (
        connection.SchemaEditorClass is not DatabaseSchemaEditor
        or settings.DATABASE_ROUTERS
        or class_prepared.has_listeners()
        or type(state) is not ProjectState
        or "apps" not in vars(state)
        or state.apps.real_models
        or state.apps._pending_operations
        or not migration.operations
    ):
        return None
    required = _requirements(migration)
    if required is None:
        return None
    tables, created, dependencies = required
    if created.intersection(state.models):
        return None
    roots = (tables | dependencies) - created
    graph = planner([(key, edges(model)) for key, model in state.models.items()])
    selected = graph.dependencies(list(roots))
    if selected is None or len(selected) >= len(state.models):
        return None
    subset = {}
    for key in selected:
        model = state.models[key]
        if (
            model.bases != (models.Model,)
            or model.options.get("proxy")
            or not _local_options(model.options)
            or any(
                not type(manager).__module__.startswith("django.") for _, manager in model.managers
            )
            or not all(map(_builtin, model.fields.values()))
        ):
            return None
        subset[key] = model.clone()
    # Never share model classes with a saved snapshot. Force the initial
    # render so Django still validates each subsequent state transition.
    local = ProjectState(models=subset)
    local.apps = StateApps(local.real_apps, local.models)
    local.is_delayed = state.is_delayed
    return local, tables


def restore_state(state, local, tables):
    """Rejoin changed definitions only. Never expose a reduced app registry."""
    for key, model in local.models.items():
        if key in tables:
            state.models[key] = model
    state._relations = None
    state.is_delayed = local.is_delayed
    state.apps = StateApps(state.real_apps, state.models)
