"""Advisory analyzer observations per draft cell: references, test runners, duplicates and symbols.

Advisory only. Nothing here deletes, gates, scores or qualifies a cell. Every observation
names its analyzer and the commit it was measured at. UNKNOWN is a legitimate result:
not proven alive is not proven dead. Text matches are candidates, never ownership proof.
"""
from collections import Counter, defaultdict
from pathlib import Path, PurePosixPath
import ast
import hashlib
import json
import re

from analyzer_lanes import lane_coverage, test_runner
from classification import classify
from identity import MARKER_PREFIX_LINES, identity
from snapshot import batch_blobs, snapshot

SCHEMA = 'eveos.dex.analyzer-observation.v1'
SOURCE = ('tools/dex/analyzer_evidence.py', 'tools/dex/analyzer_lanes.py')
ANALYZERS = ('references', 'test-runner', 'duplicates', 'python-symbols', 'statement-execution')
TEXT_LIMIT = 3_000_000
TOKEN = re.compile(r'[A-Za-z0-9_.\-]+')
STEM_SUFFIXES = {'.py', '.js', '.mjs', '.cjs', '.ts'}
DUP_SUFFIXES = ('.js', '.cjs', '.mjs', '.py', '.css')
WINDOW, MIN_SHARED_WINDOWS, MAX_GROUP = 12, 8, 6
COMMENT = re.compile(r'^\s*(//|#|\*|/\*)')
TRIVIAL = frozenset(('}', '});', '})', ')', '];', '},', '{'))
LIMIT = 8


def analyzer_digest():
    here = Path(__file__).resolve().parent
    digest = hashlib.sha256()
    for name in SOURCE:
        digest.update(name.encode() + b'\0' + (here / PurePosixPath(name).name).read_bytes().replace(b'\r\n', b'\n'))
    return digest.hexdigest()


class Snapshot:
    """Committed text for one exact commit. No worktree bytes are read."""
    def __init__(self, repo, ref='HEAD'):
        self.repo = Path(repo)
        self.commit, self.tree, self.entries = snapshot(self.repo, ref)
        self.by_path = {e.path: e for e in self.entries}

        def decode(entry, data):
            return None if b'\0' in data[:4096] else data.decode('utf-8-sig', 'replace')
        blobs = batch_blobs(self.repo, self.entries, TEXT_LIMIT, decode)
        self.text = {e.path: blobs[e.oid] for e in self.entries if blobs.get(e.oid) is not None}
        self.classes = {e.path: classify(e) for e in self.entries}
        self.referrers = {}

    def identity(self, path):
        entry = self.by_path[path]
        _, _, placement, _ = self.classes[path]
        text = self.text.get(path)
        prefix = text.splitlines()[:MARKER_PREFIX_LINES] if text is not None else None
        try:
            return identity(entry, self.commit, prefix, placement)
        except ValueError as error:
            return None, 'identity-error: ' + str(error)


def token_index(snap):
    occurrences = defaultdict(set)
    for path, text in snap.text.items():
        tokens = set(TOKEN.findall(text))
        for token in list(tokens):
            tokens.update(token.split('.'))
        for token in tokens:
            occurrences[token].add(path)
    return occurrences


def reference_keys(path):
    name = PurePosixPath(path).name
    suffix = PurePosixPath(path).suffix.lower()
    keys = {name}
    if suffix in STEM_SUFFIXES:
        keys.add(name.rsplit('.', 1)[0])
    return keys


def references(snap, occurrences):
    """Tracked files naming a cell by basename, stem or dotted-module component."""
    stems = Counter(name for path in snap.by_path for name in reference_keys(path) - {PurePosixPath(path).name})
    rows = {}
    for path in snap.by_path:
        keys = reference_keys(path)
        found = set().union(*(occurrences.get(key, set()) for key in keys)) - {path}
        documents = sorted(p for p in found if PurePosixPath(p).suffix.lower() in ('.md', '.rst', '.txt'))
        snap.referrers[path] = found
        exact = occurrences.get(PurePosixPath(path).name, set()) - {path}
        rows[path] = dict(referencingFiles=len(found), byBasename=len(exact), sample=sorted(found)[:3],
                          documentationFiles=len(documents), keys=sorted(keys), ambiguousStem=any(stems[key] > 1 for key in keys),
                          basis='TEXT_TOKEN_CANDIDATES')
    return rows


def duplicates(snap):
    """Twelve normalized-line window hashing; peers share at least eight windows."""
    windows = defaultdict(set)
    for path, text in snap.text.items():
        if not path.endswith(DUP_SUFFIXES) or 'node_modules/' in path or path.endswith('.min.js'):
            continue
        lines = [(i, re.sub(r'\s+', ' ', line.strip())) for i, line in enumerate(text.split('\n'))
                 if line.strip() and not COMMENT.match(line) and len(line.strip()) > 3 and line.strip() not in TRIVIAL]
        for k in range(len(lines) - WINDOW + 1):
            digest = hashlib.md5('\n'.join(x[1] for x in lines[k:k + WINDOW]).encode()).digest()
            windows[digest].add((path, k, tuple(x[0] for x in lines[k:k + WINDOW])))
    pairs, spans = Counter(), defaultdict(lambda: defaultdict(set))
    for members in windows.values():
        paths = sorted({m[0] for m in members})
        if not 2 <= len(paths) <= MAX_GROUP:
            continue
        for i, a in enumerate(paths):
            for b in paths[i + 1:]:
                pairs[a, b] += 1
        for path, _, lines in members:
            for peer in paths:
                if peer != path:
                    spans[path][peer].update(lines)
    peers = defaultdict(dict)
    for (a, b), count in pairs.items():
        if count >= MIN_SHARED_WINDOWS:
            peers[a][b] = peers[b][a] = count
    rows = {}
    for path, found in peers.items():
        lines = set().union(*(spans[path][peer] for peer in found))
        ordered = sorted(found, key=lambda p: (-found[p], p))
        rows[path] = dict(duplicatedLines=len(lines), peerCount=len(found),
                          peers=[dict(path=p, sharedWindows=found[p]) for p in ordered[:LIMIT]],
                          basis='EXACT_NORMALIZED_WINDOWS; not semantic redundancy')
    return rows


def python_symbols(snap, occurrences):
    """Top-level definitions never named elsewhere; a stdlib stand-in for a vulture pass."""
    rows = {}
    for path, text in snap.text.items():
        if not path.endswith('.py') or snap.classes[path][1] == 'excluded-scope':
            continue
        try:
            tree = ast.parse(text)
        except (SyntaxError, ValueError):
            rows[path] = dict(state='UNKNOWN', reason='not parseable by the running Python', unreferenced=[])
            continue
        names = [node.name for node in tree.body
                 if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                 and not node.name.startswith(('__', 'test')) and node.name not in ('setUpModule', 'tearDownModule')
                 and not any('TestCase' in ast.unparse(base) for base in getattr(node, 'bases', ()))]
        unused = [name for name in names if not (occurrences.get(name, set()) - {path})
                  and len(re.findall(r'(?<![\w.])' + re.escape(name) + r'\b', text)) <= 1]
        rows[path] = dict(state='CANDIDATES' if unused else 'NONE_FOUND', topLevelDefinitions=len(names),
                          unreferenced=unused[:LIMIT], unreferencedCount=len(unused),
                          basis='TEXT_TOKEN_CANDIDATES; dynamic and external use not excluded')
    return rows


def statement_execution(snap, receipts):
    """Join existing capture-statement-execution receipts on exact path and blob revision."""
    from cell_review import read_bounded
    from runtime_statement_evidence import SCHEMA as RECEIPT_SCHEMA
    rows = {}
    for path, pin in receipts:
        raw = read_bounded(Path(path).absolute())
        if hashlib.sha256(raw).hexdigest() != pin:
            raise ValueError('Statement execution receipt does not match its pin')
        data = json.loads(raw)
        if data.get('schema') != RECEIPT_SCHEMA or data.get('status') != 'PASS':
            raise ValueError('Unsupported statement execution receipt')
        for cell in data['cells']:
            entry = snap.by_path.get(cell['path'])
            if entry is None or entry.oid != cell['revision']:
                continue
            row = rows.setdefault(cell['path'], dict(observedStatements=0, fixtures=[], receiptCommits=[]))
            row['observedStatements'] += len(cell['observed'])
            row['fixtures'].append(data['fixture'])
            row['receiptCommits'].append(data['commit'])
    for row in rows.values():
        row['state'] = 'OBSERVED' if row['observedStatements'] else 'NO_OBSERVED_STATEMENTS'
    return rows


def ledger_identities(repo, ref, ledger):
    from scorecard import exact_ledger
    data, _, digest = exact_ledger(Path(repo), ref, Path(ledger))
    return {r['path']: r['id'] for r in data['records'] if r['state'] == 'active'}, digest


def measure(repo, ref='HEAD', *, paths=None, ledger=None, receipts=()):
    """Return (snapshot, {path: {analyzer: result}}) for all cells or only the listed paths."""
    snap = Snapshot(repo, ref)
    occurrences = token_index(snap)
    refs = references(snap, occurrences)
    results = defaultdict(dict)
    for name, rows in (('references', refs), ('test-runner', test_runner(snap, refs, lane_coverage(snap))),
                       ('duplicates', duplicates(snap)), ('python-symbols', python_symbols(snap, occurrences)),
                       ('statement-execution', statement_execution(snap, receipts) if receipts else {})):
        for path, row in rows.items():
            if paths is None or path in paths:
                results[path][name] = row
    snap.ledger = ledger_identities(repo, ref, ledger) if ledger else None
    return snap, results


def observations(snap, results):
    digest = analyzer_digest()
    ids, pin = snap.ledger or (None, None)
    for path in sorted(results):
        if ids is not None:
            cell, state = ids.get(path), 'ledger-draft'
        else:
            cell, state = snap.identity(path)
        for analyzer in ANALYZERS:
            if analyzer in results[path]:
                yield dict(schema=SCHEMA, advisory='ADVISORY_ONLY', analyzer=analyzer, analyzerSource=SOURCE,
                           analyzerSha256=digest, commit=snap.commit, tree=snap.tree, path=path,
                           revision=snap.by_path[path].oid, draftIdentity=cell, identityState=state,
                           ledgerSha256=pin, result=results[path][analyzer])


def summarize(snap, results):
    cells = len(snap.entries)
    counts = {name: sum(name in row for row in results.values()) for name in ANALYZERS}
    runner = Counter(row['test-runner']['state'] for row in results.values() if 'test-runner' in row)
    symbols = Counter(row['python-symbols']['state'] for row in results.values() if 'python-symbols' in row)
    referenced = sum(row['references']['referencingFiles'] > 0 for row in results.values() if 'references' in row)
    return dict(schema='eveos.dex.analyzer-summary.v1', commit=snap.commit, tree=snap.tree, cells=cells,
                cellsWithEvidence=counts, referencedCells=referenced, unreferencedCells=cells - referenced,
                testRunnerStates=dict(runner), pythonSymbolStates=dict(symbols),
                duplicateCells=counts['duplicates'],
                duplicatedLines=sum(r['duplicates']['duplicatedLines'] for r in results.values() if 'duplicates' in r),
                qualification='NOT_QUALIFIED', clauseScoresIssued=0,
                limitations='Advisory candidates only. Unknown is not dead; references are textual; '
                            'duplicates are exact normalized windows; no cell is modified or retired.')


def cell_evidence(repo, commit, paths):
    """Advisory lookup hook: per-path analyzer results at the exact looked-up commit."""
    snap, results = measure(repo, commit, paths=set(paths))
    return {path: dict(commit=snap.commit, analyzerSha256=analyzer_digest(), advisory='ADVISORY_ONLY',
                       **{name: results[path].get(name, 'NOT_APPLICABLE') for name in ANALYZERS[:4]})
            for path in paths}


def arguments(sub):
    command = sub.add_parser('analyzer-evidence', help='Advisory per-cell analyzer observations (JSONL); no scores')
    command.add_argument('--repo', type=Path, required=True)
    command.add_argument('--ref', default='HEAD')
    command.add_argument('--out', type=Path, required=True)
    command.add_argument('--ledger', type=Path, help='Exact draft ledger supplying identities instead of proposals')
    command.add_argument('--execution-receipt', nargs=2, action='append', default=[], metavar=('FILE', 'SHA256'))


def cli(args):
    from cohort_packet import external
    target = external(args.out, args.repo)
    target.mkdir(parents=True, exist_ok=False)
    snap, results = measure(args.repo, args.ref, ledger=args.ledger, receipts=args.execution_receipt)
    with (target / 'observations.jsonl').open('x', encoding='utf-8') as stream:
        for row in observations(snap, results):
            stream.write(json.dumps(row, sort_keys=True) + '\n')
    summary = summarize(snap, results)
    (target / 'summary.json').write_text(json.dumps(summary, indent=2, sort_keys=True) + '\n', encoding='utf-8')
    print('DEX_ANALYZER_EVIDENCE', json.dumps({k: summary[k] for k in ('commit', 'cells', 'cellsWithEvidence')}))
    return summary


def attach(args, result, commit, path=None):
    """Opt-in advisory-cell/find-capability surface; the lookup itself is unchanged."""
    if not getattr(args, 'analyzer_evidence', False):
        return result
    items = result.get('results') if args.command == 'find-capability' else None
    paths = [item['path'] for item in items] if items is not None else [path]
    evidence = cell_evidence(args.repo, commit, paths)
    for item in items if items is not None else ():
        item['analyzerEvidence'] = evidence[item['path']]
    if items is None:
        result['analyzerEvidence'] = evidence[path]
    return result
