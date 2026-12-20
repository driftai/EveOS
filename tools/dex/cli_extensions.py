"""Subcommands that live outside dex.py, so adding one never edits the pinned CLI entry.

Each module named here provides arguments(sub) to register its parser and cli(args) to run.
"""
import importlib

MODULES = ('find', 'freshness')


def register(sub):
    extensions = {}
    for name in MODULES:
        module = importlib.import_module(name)
        module.arguments(sub)
        extensions[name] = module
    return extensions
