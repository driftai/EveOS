"""Carry a check's last pass forward while nothing it touched has changed.

Every `dex observe` run records the check's footprint: each repository file it executed or read
(Node and Python code, page scripts, fixtures, HTML, config), keyed by content hash, plus the npm
script bodies it ran through and the runtime versions. With `--reuse`, a check whose last result
was a pass and whose footprint is byte-for-byte unchanged is not run again; its pass carries.
Anything changed reruns the whole check, and the report says how much of its footprint was the
same. Failures never carry. Carried passes never expire; DEX_FULL=1 runs everything for a full
recheck and refreshes every footprint. Files outside the repository and network services are not
part of a footprint, so a check that depends on them should run with DEX_FULL=1.
"""
import hashlib, json, os, platform, subprocess, sys, time
from pathlib import Path

STORE = Path('data/runtime/dex-observations/footprints.json')
SCHEMA = 'eveos.dex.check-footprints.v1'
SKIP = ('data/runtime/', '.git/', 'node_modules/', '.venv/')  # Dependencies count through the lockfile.
CODE = ('.js', '.mjs', '.cjs', '.py')
# package.json is replaced by the bodies of the scripts the check runs; the observer's own preload is
# instrumentation, not an input of the check.
SELF = {'package.json', 'tools/dex/page_coverage.cjs'}


def blob(root, path):
    try:
        raw = (Path(root) / path).read_bytes()
    except OSError:
        return None
    return hashlib.sha1(b'blob %d\0' % len(raw) + raw).hexdigest()


def relevant(path):
    parts = Path(path).parts
    return (path not in SELF and not path.startswith(SKIP) and '..' not in parts
            and '__pycache__' not in parts and not path.endswith('.pyc'))


def scripts(root, argv):
    """Bodies of the npm scripts the command reaches, so editing another script reruns nothing."""
    if len(argv) < 3 or argv[0] != 'npm' or argv[1] != 'run':
        return None
    names = [a for a in argv[2:] if not a.startswith('-')][:1]
    try:
        table = json.loads((Path(root) / 'package.json').read_text(encoding='utf-8'))['scripts']
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'qualification'))
        from eveos_qualification_manifest import transitive_inventory
        records, _ = transitive_inventory(names, table)
    except Exception:
        return 'unresolved'
    bodies = sorted({f"{r['id']}={table[r['id']]}" for r in records if r['kind'] == 'script'})
    return hashlib.sha256('\n'.join(bodies).encode()).hexdigest()


def context(root, argv):
    node = subprocess.run(['node', '--version'], capture_output=True, text=True).stdout.strip()
    return dict(scripts=scripts(root, argv), node=node, python=platform.python_version(),
                lock=blob(root, 'package-lock.json'), argv=argv)


def load(root):
    try:
        data = json.loads((Path(root) / STORE).read_text(encoding='utf-8'))
        if data.get('schema') == SCHEMA:
            return data
    except (OSError, ValueError):
        pass
    return dict(schema=SCHEMA, checks={})


def decide(root, argv):
    """(carry, unchanged share, changed paths) for this command's last footprint."""
    entry = load(root)['checks'].get(' '.join(argv))
    if not entry:
        return False, 0.0, ['no earlier run']
    weights = entry['files']
    changed = sorted(p for p, row in weights.items() if blob(root, p) != row['blob'])
    total = sum(row['weight'] for row in weights.values()) or 1
    same = 1 - sum(weights[p]['weight'] for p in changed) / total
    if entry['context'] != context(root, argv):
        changed.insert(0, 'scripts or runtime')
        same = min(same, 0.0)
    if entry.get('seededFrom') and not changed:
        changed = [p for p in data_changes(root, entry['seededFrom']) if p not in entry.get('seedReviewed', [])]
    return entry['exit'] == 0 and not changed, same, changed


def data_changes(root, commit):
    """A footprint seeded from a run without read tracking only holds while no non-code file changed."""
    out = subprocess.run(['git', 'diff', '--name-only', commit, '--'], cwd=root, capture_output=True, text=True)
    if out.returncode:
        return ['seed commit unavailable']
    paths = out.stdout.split() + subprocess.run(['git', 'ls-files', '--others', '--exclude-standard'], cwd=root,
                                               capture_output=True, text=True).stdout.split()
    return sorted(p for p in paths if relevant(p) and not p.endswith(CODE))[:20]


def entry(root, argv):
    return load(root)['checks'].get(' '.join(argv))


def record(root, argv, code, weights, **extra):
    """Store the footprint from what this run executed and read; weights = {path: hit count}."""
    files = {p: dict(blob=b, weight=max(1, w)) for p, w in sorted(weights.items())
             if relevant(p) and (b := blob(root, p))}
    store = load(root)
    store['checks'][' '.join(argv)] = dict(exit=code, at=int(time.time()), context=context(root, argv), files=files,
                                           **extra)
    target = Path(root) / STORE
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix('.tmp')
    tmp.write_text(json.dumps(store, sort_keys=True), encoding='utf-8')
    os.replace(tmp, target)
    return len(files)
