"""Read-only native context smoke. Private awareness inputs/outputs stay external."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'fixtures'))
from run import git
from context_inventory import inventory_from_tree
from context_awareness import awareness_from_inventory, reconcile, validate_report


def snapshot(commit):
    return inventory_from_tree(git(ROOT, 'ls-tree', '-r', '-z', commit, '--', 'docs', 'tools', 'tests', 'AGENTS.md', 'README.md'), commit)


def head():
    return {'commit': git(ROOT, 'rev-parse', 'HEAD').decode().strip(),
            'tree': git(ROOT, 'rev-parse', 'HEAD^{tree}').decode().strip()}


def external(path):
    path = path.resolve()
    if ROOT == path or ROOT in path.parents or path in ROOT.parents:
        raise ValueError('AWARENESS_PRIVATE_PATH_MUST_BE_EXTERNAL')
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--awareness', type=Path)
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    before = head(); inventory = snapshot(before['commit'])
    if not all(inventory['counts'].values()):
        raise ValueError('AWARENESS_SURFACES_MISSING')
    if args.awareness:
        if not args.out:
            raise ValueError('AWARENESS_EXTERNAL_REPORT_REQUIRED')
        path = external(args.awareness)
        if not path.is_file() or path.stat().st_size > 4 * 1024 * 1024:
            raise ValueError('AWARENESS_INPUT_BOUND')
        awareness = json.loads(path.read_bytes()); basis = 'reviewed'
    else:
        parents = git(ROOT, 'rev-list', '--parents', '-n', '1', before['commit']).decode().split()
        basis = 'parent' if len(parents) > 1 else 'none'
        awareness = awareness_from_inventory(snapshot(parents[1])) if basis == 'parent' else {
            'schema': 1, 'reviewed': [], 'authority': None, 'routing': None, 'claims': []}
    report = reconcile(inventory, before, awareness, basis=basis)
    validate_report(report, inventory, before, awareness, basis=basis)
    if head() != before:
        raise ValueError('AWARENESS_SOURCE_CHANGED')
    if args.out:
        output = external(args.out)
        with output.open('x', encoding='utf-8', newline='\n') as file:
            json.dump(report, file, indent=2); file.write('\n')
    # Do not emit private claim/asset details into shared guardrail stdout.
    print(json.dumps({'source': before, 'basis': basis, 'assets': report['assetCount'],
                      'findings': len(report['findings']), 'continuity': report['continuity'],
                      'claimsCarried': len(report['carriedClaims'])}, sort_keys=True))
    print('CONTEXT_AWARENESS_SMOKE_OK' if report['continuity'] != 'MISMATCH' else 'CONTEXT_AWARENESS_CURSOR_MISMATCH')
    return 0 if report['continuity'] != 'MISMATCH' else 1


if __name__ == '__main__':
    try:
        sys.exit(main())
    except Exception as exc:
        # Avoid leaking arbitrary external inputs or paths in shared logs.
        print('CONTEXT_AWARENESS_SMOKE_BLOCKED: ' + type(exc).__name__, file=sys.stderr)
        sys.exit(1)
