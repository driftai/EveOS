"""Subcommands that live outside dex.py, so adding one never edits the pinned CLI entry.

Each module named here provides arguments(sub) to register its parser and cli(args) to run;
COMMAND names its subcommand when that differs from the module name.
"""
import argparse
import importlib
from pathlib import Path
import sys

MODULES = ('find', 'freshness', 'living_identity', 'impact', 'leads', 'execution_observations', 'check_lanes',
           'usefulness', 'cell_report', 'genesis', 'admission', 'brief', 'cycle', 'gap_inspector')
FAST_MAP = {
    'find': 'find',
    'freshness': 'freshness',
    'living-identity': 'living_identity',
    'impact': 'impact',
    'leads': 'leads',
    'observe': 'execution_observations',
    'lanes': 'check_lanes',
    'useful': 'usefulness',
    'cells': 'cell_report',
    'genesis': 'genesis',
    'admit': 'admission',
    'brief': 'brief',
    'cycle': 'cycle',
    'gaps': 'gap_inspector',
}


def register(sub):
    extensions = {}
    for name in MODULES:
        module = importlib.import_module(name)
        module.arguments(sub)
        extensions[getattr(module, 'COMMAND', name)] = module
    return extensions


def fast_dispatch(argv=None):
    """Import and run only the requested extension subcommand, skipping full parser registration."""
    tokens = sys.argv[1:] if argv is None else list(argv)
    if not tokens or tokens[0] not in FAST_MAP:
        return False
    module = importlib.import_module(FAST_MAP[tokens[0]])
    parser = argparse.ArgumentParser(prog=Path(sys.argv[0]).name if sys.argv else 'dex.py')
    sub = parser.add_subparsers(dest='command', required=True)
    module.arguments(sub)
    args = parser.parse_args(tokens)
    module.cli(args)
    return True
