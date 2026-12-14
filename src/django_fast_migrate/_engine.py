"""Accelerate only the preparation pass of Django 5.2's rollback executor."""

from __future__ import annotations

import os
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from functools import wraps
from threading import RLock

import django
from django.db import migrations, models
from django.db.migrations.executor import MigrationExecutor
from django.db.migrations.migration import Migration
from django.db.migrations.state import ProjectState, StateApps

from ._planner import PythonPlanner, ScratchState, edges


@dataclass
class Stats:
    backend: str
    plans: int = 0
    fallbacks: int = 0
    snapshots: int = 0
    reloads: int = 0
    models_selected: int = 0


_ALLOWED = frozenset(
    {
        migrations.CreateModel,
        migrations.DeleteModel,
        migrations.AddField,
        migrations.RemoveField,
        migrations.AlterField,
        migrations.RenameField,
        migrations.RenameModel,
        migrations.AlterModelManagers,
        migrations.AlterModelOptions,
        migrations.AlterUniqueTogether,
        migrations.AddIndex,
        migrations.RemoveIndex,
        migrations.RenameIndex,
        migrations.AddConstraint,
        migrations.RemoveConstraint,
        migrations.RunPython,
        migrations.RunSQL,
        migrations.SeparateDatabaseAndState,
    }
)


def _model_supported(bases, options):
    # Method-only mixins don't add parents to the dependency graph. A model
    # reference (including a string base) needs Django's inheritance handling.
    return (
        bool(bases)
        and bases[-1] is models.Model
        and not options.get("proxy")
        and all(
            type(base) is type
            and not issubclass(base, models.Model)
            and not hasattr(base, "_meta")
            and all("__init_subclass__" not in vars(cls) for cls in base.__mro__[:-1])
            for base in bases[:-1]
        )
    )


def _field_supported(field):
    return not field.is_relation or type(field) in (
        models.ForeignKey,
        models.OneToOneField,
        models.ManyToManyField,
    )


def _extension_supported(op):
    # Don't import a PostgreSQL driver or pgvector on a SQLite-only install.
    cls = type(op)
    if cls.__module__ == "django.contrib.postgres.operations":
        from django.contrib.postgres.operations import CreateExtension, TrigramExtension

        known = (CreateExtension, TrigramExtension)
    elif cls.__module__ == "pgvector.django.extensions":
        from django.contrib.postgres.operations import CreateExtension
        from pgvector.django import VectorExtension

        known = (VectorExtension,)
    else:
        return False
    # Only the database methods do work. Django still runs those itself.
    return cls in known and cls.state_forwards is CreateExtension.state_forwards


def _supported(operations):
    for op in operations:
        if type(op) not in _ALLOWED and not _extension_supported(op):
            return False
        if isinstance(op, migrations.CreateModel):
            if not _model_supported(op.bases, op.options):
                return False
            fields = (field for _, field in op.fields)
        elif isinstance(op, (migrations.AddField, migrations.AlterField)):
            fields = (op.field,)
        else:
            fields = ()
        if not all(map(_field_supported, fields)):
            return False
        if not _supported(getattr(op, "state_operations", ())):
            return False
    return True


def _preparation_supported(executor, plan, full_plan, advance):
    """Mirror the rendered portion of Django 5.2's backwards preparation pass."""
    pending = {m for m, _ in plan}
    applied = executor.loader.applied_migrations
    started = False
    for migration, _ in full_plan:
        if migration in pending:
            started = True
            pending.remove(migration)
        elif not started or (migration.app_label, migration.name) not in applied:
            continue
        if type(migration).mutate_state is not advance or not _supported(migration.operations):
            return False
        if not pending:
            return True
    return False


class _Plan:
    def __init__(self, stats, targets):
        self.stats = stats
        self.targets = targets
        self.graph = None
        self.current = None

    def advance(self, original, migration, state, preserve):
        if self.graph is None:
            # Django built the unrendered prefix. Check its surviving models
            # before touching the registry, even if their operations were skipped.
            if not all(
                _model_supported(model.bases, model.options)
                and all(map(_field_supported, model.fields.values()))
                for model in state.models.values()
            ):
                self.stats.fallbacks += 1
                self.targets.clear()
                return original(migration, state, preserve=preserve)
            planner = _planner(self.stats.backend)
            self.graph = planner([(k, edges(m)) for k, m in state.models.items()])
            self.stats.plans += 1
        if preserve:
            target = state.clone()
            # Only the transient planning registry is reused. Hand Django an
            # independently rendered snapshot BEFORE mutating the working copy.
            # A shallow registry clone shares model classes and related fields.
            state.apps = StateApps(state.real_apps, state.models)
            self.stats.snapshots += 1
            self.current = target
            self.targets.remove(migration)
        else:
            target = state
        scratch = ScratchState(target, self.graph, self.stats)
        original(migration, scratch, preserve=False)
        scratch.transfer(target)
        return target


def _planner(backend):
    if backend == "python":
        return PythonPlanner
    if backend != "rust":
        raise ValueError("backend must be 'rust' or 'python'")
    from ._native import Planner

    return Planner


_active = ContextVar("django_fast_migrate_scope", default=None)
_plan = ContextVar("django_fast_migrate_plan", default=None)
_lock = RLock()
_global = None
_scopes = 0
_originals = {}


def _patch():
    if _originals:
        return
    backwards = MigrationExecutor._migrate_all_backwards
    mutate = Migration.mutate_state

    @wraps(backwards)
    def prepare(self, plan, full_plan, fake):
        stats = _active.get() or _global
        session = None
        if stats is not None:
            if (
                fake
                or self.connection.vendor not in ("sqlite", "postgresql")
                or type(self) is not MigrationExecutor
                or not isinstance(full_plan, (list, tuple))
                or not isinstance(plan, (list, tuple))
                or not _preparation_supported(self, plan, full_plan, advance)
            ):
                stats.fallbacks += 1
            else:
                session = _Plan(stats, {m for m, _ in plan})
        token = _plan.set(session)
        try:
            return backwards(self, plan, full_plan, fake)
        finally:
            _plan.reset(token)

    @wraps(mutate)
    def advance(self, project_state, preserve=True):
        session = _plan.get()
        if (
            session is not None
            and session.targets
            and type(project_state) is ProjectState
            and "apps" in project_state.__dict__
            and (
                (preserve and self in session.targets)
                or (not preserve and project_state is session.current)
            )
        ):
            return session.advance(mutate, self, project_state, preserve)
        return mutate(self, project_state, preserve=preserve)

    _originals[MigrationExecutor, "_migrate_all_backwards"] = backwards, prepare
    _originals[Migration, "mutate_state"] = mutate, advance
    for (owner, name), (_, replacement) in _originals.items():
        setattr(owner, name, replacement)


def _restore_if_idle():
    if _global is not None or _scopes:
        return
    for (owner, name), (original, replacement) in _originals.items():
        if getattr(owner, name) is replacement:
            setattr(owner, name, original)
    _originals.clear()


def _new_stats(backend):
    if os.getenv("DJANGO_FAST_MIGRATE_DISABLE") == "1":
        return Stats("disabled")
    if django.VERSION[:2] != (5, 2):
        raise RuntimeError("django-fast-migrate 0.0.1 supports Django 5.2 only")
    _planner(backend)
    return Stats(backend)


def installed():
    """Whether this context or the process opted in."""
    return _active.get() is not None or _global is not None


def install(*, backend="rust"):
    """Opt in for this entire test process. Repeated calls are idempotent."""
    global _global
    with _lock:
        if _global is not None:
            if _global.backend != backend:
                raise RuntimeError("Uninstall the current backend before switching")
            return _global
        stats = _new_stats(backend)
        if stats.backend != "disabled":
            _patch()
            _global = stats
        return stats


def uninstall():
    """End process-wide acceleration without disturbing open contexts."""
    global _global
    with _lock:
        _global = None
        _restore_if_idle()


@contextmanager
def accelerated(*, backend="rust"):
    """Opt in for one block, with automatic restoration even after a failure."""
    global _scopes
    stats = _new_stats(backend)
    if stats.backend == "disabled":
        yield stats
        return
    with _lock:
        _patch()
        _scopes += 1
    token = _active.set(stats)
    try:
        yield stats
    finally:
        _active.reset(token)
        with _lock:
            _scopes -= 1
            _restore_if_idle()
