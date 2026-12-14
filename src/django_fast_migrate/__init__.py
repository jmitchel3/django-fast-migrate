"""Opt-in rollback planning for Django 5.2 migration tests."""

from ._engine import Stats, accelerated, install, installed, uninstall

__version__ = "0.0.2"
__all__ = ["Stats", "accelerated", "install", "installed", "uninstall"]
