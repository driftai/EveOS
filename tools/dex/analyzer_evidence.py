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
import os
import subprocess
import sys
import re

from analyzer_lanes import lane_coverage, test_runner
from classification import classify
from identity import MARKER_PREFIX_LINES, identity
from snapshot import batch_blobs, git, snapshot

SCHEMA = 'eveos.dex.analyzer-observation.v1'
SOURCE = ('tools/dex/analyzer_evidence.py', 'tools/dex/analyzer_lanes.py', 'tools/dex/qualification_capture.py',
          'tools/dex/qualification_evidence.py', 'tools/dex/runtime_statement_evidence.py',
          'tools/dex/review_pack_measurement.py', 'tools/dex/flow_sensor.cjs', 'tools/dex/historical_qualification_evidence.py')
ANALYZERS = ('references', 'test-runner', 'duplicates', 'python-symbols', 'statement-execution', 'duplicate-remediation')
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

    def identity(self, path, *, commit=None):
        entry = self.by_path[path]
        _, _, placement, _ = self.classes[path]
        text = self.text.get(path)
        prefix = text.splitlines()[:MARKER_PREFIX_LINES] if text is not None else None
        try:
            return identity(entry, commit or self.commit, prefix, placement)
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


DUPLICATE_REVIEW_DATA = 'tools/dex/duplicate_reviews.json'


def duplicate_review_evidence(snap, rows):
    from advisory_reviews import DISPOSITIONS
    from cell_review import require, unique_fields
    from historical_qualification_evidence import linear_changes

    raw = snap.text.get(DUPLICATE_REVIEW_DATA)
    if raw is None:
        return {}
    data = json.loads(raw, object_pairs_hook=unique_fields)
    require(data['schema'] == 'eveos.dex.duplicate-review-context.v1'
            and isinstance(data['reviews'], list) and len(data['reviews']) <= 48,
            'Invalid retained duplicate review data')
    repairs, histories, seen = defaultdict(list), {}, set()
    for review in data['reviews']:
        disposition, sources, tests, origin = (review[key] for key in ('disposition', 'sources', 'tests', 'reviewedAt'))
        repair = disposition == 'avoidable-duplication'
        require(disposition in DISPOSITIONS & {'intentional-redundancy', 'avoidable-duplication'}
                and isinstance(sources, list) and len(sources) == 2
                and isinstance(tests, list) and 1 <= len(tests) <= 8
                and isinstance(origin, str) and re.fullmatch(r'[a-f0-9]{40}', origin)
                and isinstance(review['contract'], str) and 8 <= len(review['contract']) <= 500,
                'Invalid duplicate review scope')
        extra = [review['replacement']] if repair else []
        if repair:
            require(isinstance(review['beforeCommit'], str)
                    and re.fullmatch(r'[a-f0-9]{40}', review['beforeCommit']) and review['beforeCommit'] != origin,
                    'A consolidation must name its exact before snapshot')
        bound = set(sources + tests + extra)
        pair = frozenset(sources)
        require(all(isinstance(path, str) for path in bound) and len(pair) == 2 and pair not in seen,
                'Repeated or invalid duplicate review pair')
        seen.add(pair)
        a, b = sources
        matches = [peer for path, other in ((a, b), (b, a))
                   for peer in rows.get(path, {}).get('peers', []) if peer['path'] == other]
        if not repair and not matches:
            continue
        if origin not in histories:
            try:
                histories[origin] = linear_changes(snap.repo, origin, snap.commit, limit=512)
            except subprocess.CalledProcessError:
                histories[origin] = None
        changed = histories[origin]
        if changed is None:
            state = 'REVIEW_HISTORY_UNAVAILABLE'
        elif bound & changed or not bound <= snap.by_path.keys() or (repair and matches):
            state = 'REASSESS_CHANGED_INPUTS'
        else:
            state = 'REVIEWED_CONSOLIDATION' if repair else 'REVIEWED_DISTINCT_CONTRACT'
        context = dict(review, state=state, disposition=disposition if state.startswith('REVIEWED_') else 'unresolved',
                       basis='RETAINED_FIXTURE_REVIEW; reviewed sources and tests only, not a fresh test or full dependency proof')
        for peer in matches:
            peer['review'] = context
        if repair:
            for path in set(sources + extra) & snap.by_path.keys():
                repairs[path].append(context)
    return {path: dict(reviews=reviews) for path, reviews in repairs.items()}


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


def local_receipts(snap, policies, paths, *, include_historical=False):
    """Only read registered names under the ignored checkout-local results directory."""
    from cell_review import read_bounded, require, unique_fields
    from qualification_capture import LOCAL, SCHEMA as CAPTURE_SCHEMA
    root = snap.repo.resolve()/LOCAL
    for name, policy in policies.items():
        if policy.get('collector') not in {'node','browser','python'} or paths is not None and not paths.intersection(policy['sources']):
            continue
        file = root/(name+'.json')
        if not re.fullmatch('[a-z0-9-]+', name) or not file.exists():
            continue
        try:
            raw = read_bounded(file)
            data = json.loads(raw, object_pairs_hook=unique_fields)
            require(isinstance(data, dict) and data.get('schema') == CAPTURE_SCHEMA, 'Unsupported local capture')
            if data['fixture'] == name and (data['commit'] == snap.commit or (include_historical and data.get('inputObjects'))):
                yield raw, hashlib.sha256(raw).hexdigest()
        except (OSError, ValueError, KeyError, TypeError):
            print('DEX_CAPTURE_WARNING', name, 'unreadable local capture', file=sys.stderr)


def replay_capture(snap, raw, pin, policies, parser, *, origin=None):
    """Recompute exact sites. This never creates a qualification or ledger receipt."""
    from cell_review import canonical, require, sha, unique_fields
    from js_measurement import verified_flow_parser
    from qualification_evidence import capture_rows, replay_events
    from review_pack_measurement import StatementUnits
    from runtime_statement_evidence import mapped

    data = json.loads(raw, object_pairs_hook=unique_fields)
    digest = data.pop('captureSha256', None)
    name = data['fixture']
    require(digest == sha(canonical(data)) and data.get('advisory') == 'ADVISORY_ONLY'
            and (data['commit'], data['tree']) == (origin or (snap.commit, snap.tree))
            and name in policies and policies[name].get('collector') in {'node','browser','python'},
            'Smoke capture does not match the exact checkout')
    _, cells = capture_rows(raw, name, policies[name], pin)
    sensor = StatementUnits(verified_flow_parser(parser))
    events = {}
    for path, cell in cells.items():
        entry = snap.by_path[path]
        require(entry.oid == cell['revision'] and snap.identity(path, commit=data['commit']) ==
                (cell['draftIdentity'], cell['identityState']), 'Smoke capture cell identity mismatch')
        source = git(snap.repo, 'cat-file', 'blob', entry.oid)
        sensor.add(entry, source)
        events[path] = replay_events(cell, source, data['collector'])
    for path, measurement in sensor.finish().items():
        cells[path]['observed'] = mapped(measurement, events[path])
        cells[path]['sites'] = measurement['sites']
    data['cells'] = list(cells.values())
    return data


def statement_execution(snap, receipts, paths=None, parser=None):
    """Explicit pins select only their receipts. Otherwise use exact local observations."""
    from cell_review import read_bounded, require, unique_fields
    from qualification_capture import CATALOG, SCHEMA as CAPTURE_SCHEMA
    from runtime_statement_evidence import SCHEMA as RECEIPT_SCHEMA

    policies = json.loads(snap.text[CATALOG], object_pairs_hook=unique_fields)['fixtures'] if CATALOG in snap.text else {}
    inputs = ((read_bounded(Path(path).absolute()), pin) for path, pin in receipts) if receipts else local_receipts(snap, policies, paths)
    rows, seen, ordinals = {}, set(), defaultdict(set)
    for raw, pin in inputs:
        require(hashlib.sha256(raw).hexdigest() == pin, 'Statement execution receipt does not match its pin')
        if pin in seen:
            continue
        seen.add(pin)
        data = json.loads(raw, object_pairs_hook=unique_fields)
        if data.get('schema') == CAPTURE_SCHEMA:
            try:
                parser = parser or os.environ.get('DEX_TEST_PARSER') or git(
                    snap.repo, 'config', '--local', '--default', '', '--get', 'eveos.dexFlowParser').decode().strip()
                require(parser, 'Set DEX_TEST_PARSER to the pinned Acorn file')
                data = replay_capture(snap, raw, pin, policies, parser)
            except (OSError, ValueError, KeyError, TypeError, IndexError, subprocess.SubprocessError) as exc:
                if receipts:
                    raise ValueError('Cannot verify pinned smoke capture') from exc
                if not parser:
                    print('DEX_CAPTURE_WARNING Set DEX_TEST_PARSER to the pinned Acorn file', file=sys.stderr)
                    break
                print('DEX_CAPTURE_WARNING', pin[:12], 'check parser and capture inputs', file=sys.stderr)
                continue
        elif data.get('schema') != RECEIPT_SCHEMA or data.get('status') != 'PASS':
            raise ValueError('Unsupported statement execution receipt')
        for cell in data['cells']:
            path = cell['path']
            entry = snap.by_path.get(path)
            if entry is None or entry.oid != cell['revision']:
                continue
            if snap.ledger and data['schema'] == CAPTURE_SCHEMA and snap.ledger[0].get(path) != cell['draftIdentity']:
                continue
            row = rows.setdefault(path, dict(observedStatements=0, fixtures=[], receiptCommits=[], receiptSha256=[]))
            ordinals[path].update(cell['observed'])
            row['observedStatements'] = len(ordinals[path])
            if data['schema'] == CAPTURE_SCHEMA:
                row['statementSites'] = cell['sites']
            row['fixtures'].append(data['fixture'])
            row['receiptCommits'].append(data['commit'])
            row['receiptSha256'].append(pin)
    for row in rows.values():
        row['state'] = 'OBSERVED' if row['observedStatements'] else 'NO_OBSERVED_STATEMENTS'
    return rows


def ledger_identities(repo, ref, ledger):
    from scorecard import exact_ledger
    data, _, digest = exact_ledger(Path(repo), ref, Path(ledger))
    return {r['path']: r['id'] for r in data['records'] if r['state'] == 'active'}, digest


def measure(repo, ref='HEAD', *, paths=None, ledger=None, receipts=(), parser=None):
    """Return (snapshot, {path: {analyzer: result}}) for all cells or only the listed paths."""
    snap = Snapshot(repo, ref)
    snap.ledger = ledger_identities(repo, snap.commit, ledger) if ledger else None
    occurrences = token_index(snap)
    refs = references(snap, occurrences)
    results = defaultdict(dict)
    duplicate_rows = duplicates(snap)
    repairs = duplicate_review_evidence(snap, duplicate_rows)
    for name, rows in (('references', refs), ('test-runner', test_runner(snap, refs, lane_coverage(snap))),
                       ('duplicates', duplicate_rows), ('duplicate-remediation', repairs), ('python-symbols', python_symbols(snap, occurrences)),
                       ('statement-execution', statement_execution(snap, receipts, paths, parser))):
        for path, row in rows.items():
            if paths is None or path in paths:
                results[path][name] = row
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


def cell_evidence(repo, commit, paths, receipts=(), parser=None):
    """Advisory lookup hook: per-path analyzer results at the exact looked-up commit."""
    snap, results = measure(repo, commit, paths=set(paths), receipts=receipts, parser=parser)
    digest = analyzer_digest()
    return {path: dict(commit=snap.commit, analyzerSha256=digest, advisory='ADVISORY_ONLY',
                       draftIdentity=snap.identity(path)[0], revision=snap.by_path[path].oid,
                       **{name: results[path].get(name, 'UNKNOWN' if name == 'statement-execution'
                                                  else 'NOT_APPLICABLE') for name in ANALYZERS})
            for path in paths}


def arguments(sub):
    command = sub.add_parser('analyzer-evidence', help='Advisory per-cell analyzer observations (JSONL); no scores')
    command.add_argument('--repo', type=Path, required=True)
    command.add_argument('--ref', default='HEAD')
    command.add_argument('--out', type=Path, required=True)
    command.add_argument('--ledger', type=Path, help='Exact draft ledger supplying identities instead of proposals')
    command.add_argument('--flow-parser', type=Path)
    receipt_argument(command)


def receipt_argument(command):
    command.add_argument('--execution-receipt', nargs=2, action='append', default=[], metavar=('FILE', 'SHA256'))


def cli(args):
    from cohort_packet import external
    target = external(args.out, args.repo)
    target.mkdir(parents=True, exist_ok=False)
    snap, results = measure(args.repo, args.ref, ledger=args.ledger, receipts=args.execution_receipt, parser=args.flow_parser)
    with (target / 'observations.jsonl').open('x', encoding='utf-8') as stream:
        for row in observations(snap, results):
            stream.write(json.dumps(row, sort_keys=True) + '\n')
    summary = summarize(snap, results)
    (target / 'summary.json').write_text(json.dumps(summary, indent=2, sort_keys=True) + '\n', encoding='utf-8')
    print('DEX_ANALYZER_EVIDENCE', json.dumps({k: summary[k] for k in ('commit', 'cells', 'cellsWithEvidence')}))
    return summary


def attach(args, result, commit, path=None):
    """Opt-in advisory-cell/find-capability surface; the lookup itself is unchanged."""
    if not (getattr(args, 'analyzer_evidence', False) or getattr(args, 'execution_receipt', None)):
        return result
    items = result.get('results') if args.command == 'find-capability' else None
    paths = [item['path'] for item in items] if items is not None else [path]
    evidence = cell_evidence(args.repo, commit, paths, getattr(args, 'execution_receipt', ()),
                             getattr(args, 'flow_parser', None))
    for item in items if items is not None else ():
        item['analyzerEvidence'] = evidence[item['path']]
    if items is None:
        result['analyzerEvidence'] = evidence[path]
    return result
