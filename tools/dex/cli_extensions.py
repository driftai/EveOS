"""Subcommands that live outside dex.py, so adding one never edits the pinned CLI entry.

Each module named here provides arguments(sub) to register its parser and cli(args) to run;
COMMAND names its subcommand when that differs from the module name.
"""
import importlib

MODULES = ('find', 'freshness', 'living_identity', 'impact', 'leads', 'execution_observations', 'check_lanes',
           'usefulness', 'cell_report', 'genesis', 'admission')


def register(sub):
    extensions = {}
    for name in MODULES:
        module = importlib.import_module(name)
        module.arguments(sub)
        extensions[getattr(module, 'COMMAND', name)] = module
    return extensions
