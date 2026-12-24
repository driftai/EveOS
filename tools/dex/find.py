"""dex find: advisory capability discovery for agents before they write new code.

Wraps the existing find-capability search, adds direct definition matches, ranks complete
matches first, and suggests reuse, extend or create. It never gates anything. Each query and
each recorded outcome is appended to an ignored runtime log for reuse and cost metrics.
"""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

from advisory_search import terms as words
from advisory_source import SECRET_PATTERN

LOG = 'data/runtime/dex-find/uses.jsonl'
SCHEMA = 'eveos.dex.find-use.v1'
SHORT = 3
GENERIC = frozenset('handler handlers manager helper helpers util utils data value list item items state config module index main core service'.split())
LONG = 300
DECLARATION = r'^[[:space:]]*((export|default|async)[[:space:]]+)*(function|def|class|const|let|var)[[:space:]]+'
NAMED = re.compile(DECLARATION.replace('[[:space:]]', r'[ \t]') + r'([\w$]+)', re.ASCII)
DEX = Path(__file__).resolve().with_name('dex.py')


def arguments(sub):
    p = sub.add_parser('find', help='Advisory: what already exists for this need? Reuse, extend or create.')
    p.add_argument('--semantic', action='store_true', help='Include parsed JavaScript operations')
    p.add_argument('--unlinked', action='store_true', help='Only operation peers without a direct DEX dependency edge')
    p.add_argument('--like', metavar='PATH', help='Compare operations of a committed JS or Python file')
    p.add_argument('--flow-parser', type=Path, help='Pinned Acorn file for operation search')
    p.add_argument('query', nargs='?', help='Plain description, such as "debounce a resize handler"')
    p.add_argument('--repo', type=Path, help='Repository root (default: the current checkout)')
    p.add_argument('--ref', default='HEAD', help='Committed snapshot (default: HEAD)')
    p.add_argument('--limit', type=int, default=5)
    p.add_argument('--json', action='store_true', help='Print the summary as JSON')
    p.add_argument('--record', choices=('reuse', 'extend', 'create'), help='Log what you did after looking')
    p.add_argument('--path', help='With --record: the file you reused or extended')
    p.add_argument('--no-log', action='store_true')


def repo_root(repo):
    if repo:
        return Path(repo).resolve()
    return Path(subprocess.check_output(['git', 'rev-parse', '--show-toplevel'], text=True).strip())


def search(repo, query, limit, *, ref='HEAD'):
    try:
        out = subprocess.check_output([sys.executable, '-B', str(DEX), 'find-capability', '--repo', str(repo),
                                       '--ref', ref, '--term', query, '--limit', str(max(limit * 3, 10))], cwd=repo)
    except subprocess.CalledProcessError as exc:
        raise ValueError('Capability search could not read the requested committed snapshot') from exc
    return json.loads(out)


def definitions(repo, terms, limit=8, *, commit=None, preferred=()):
    """One Git pass for direct declarations, including non-callable constants."""
    wanted = {t for t in terms if len(t) >= SHORT and t not in GENERIC and re.fullmatch('[a-z0-9_]+', t)}
    if not wanted:
        return []
    # Git -z separates the path and line number with NULs. Only LF ends a source
    # record. Unicode separators in a JS string must not create fake records.
    pattern = DECLARATION + r'[a-z0-9_$]*(' + '|'.join(sorted(wanted)) + ')'
    run = subprocess.run(['git', '-C', str(repo), 'grep', '--no-color', '-znIiE', '--max-count=16',
                          '-e', pattern, *([commit] if commit else []), '--', '.', ':!*.min.js'],
                         capture_output=True)
    if run.returncode != 1:
        run.check_returncode()
    ranks = {path:i for i,path in enumerate(preferred)}
    best = {}
    for raw in run.stdout.split(b'\n'):
        if not raw or len(raw) > LONG + 1024:
            continue
        parts = raw.split(b'\0', 2)
        if len(parts) != 3 or not parts[1].isdigit():
            continue
        path, number, text = (p.decode('utf-8', 'replace') for p in parts)
        path = path.removeprefix(commit + ':') if commit else path
        match = NAMED.match(text)
        if not match or len(text) > LONG or SECRET_PATTERN.search(match.groups()[-1]):
            continue
        score = (-len(words(match.groups()[-1]) & wanted), ranks.get(path, len(ranks)), path, int(number))
        if path not in best or score < best[path][0]:
            best[path] = (score, dict(path=path, line=int(number), text=match[0].strip()[:100]))
    return [row for _, row in sorted(best.values())[:limit]]


def summarize(result, defs, limit):
    terms = result.get('terms') or []
    intent = result.get('intent', 'capability')

    def display_role(item):
        role = item.get('responsibility')
        # A reusable test helper may own its test behavior, not the product capability.
        if item.get('category') == 'test-candidate' and role not in ('test', 'documentation'):
            return 'test-support-candidate'
        return role

    def supporting(item):
        role = display_role(item)
        return (role in ('test', 'test-support-candidate') and intent != 'test' or
                role == 'documentation' and intent != 'documentation' or
                role in ('related-candidate', 'consumer-candidate') and not item.get('directCapabilityTerms'))

    ordered = sorted(result.get('results', []),
                     key=lambda item: (supporting(item), len(item.get('missingTerms', terms)),
                                       not item.get('subsystemMatch', False)))
    def related_only(item):
        # The ranker intentionally includes file names and protocol tags in
        # lexical relevance. They do not establish a reusable implementation.
        if item.get('responsibility') not in ('related-candidate', 'consumer-candidate'):
            return False
        direct = set(item.get('directCapabilityTerms') or ())
        matched = item.get('matched') or {}
        implemented = set().union(*(matched.get(key, ()) for key in
                                   ('symbol', 'command', 'api', 'operation')))
        return not direct.intersection(implemented)

    rows = []
    for item in ordered[:limit]:
        missing = item.get('missingTerms', terms)
        hint = ('related' if supporting(item) or related_only(item) else 'reuse' if not missing else
                'extend' if len(missing) < max(len(terms), 1) else 'related')
        counts = item.get('counts', {})
        rows.append(dict(path=item['path'], hint=hint, role=display_role(item), missing=missing,
                         consumers=counts.get('consumers', 0), tests=counts.get('tests', 0)))
    hints = {row['hint'] for row in rows}
    test_paths = {item['path'] for item in result.get('results', []) if item.get('category') == 'test-candidate'}
    relevant_defs = [row for row in defs if intent == 'test' or row['path'] not in test_paths]
    verdict = 'REUSE' if 'reuse' in hints else 'EXTEND' if 'extend' in hints or relevant_defs else 'CREATE'
    return dict(commit=result.get('commit'), tree=result.get('tree'), terms=terms, verdict=verdict, rows=rows, definitions=defs)


def log(repo, record):
    target = Path(repo) / LOG
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open('a', encoding='utf-8') as handle:
            handle.write(json.dumps(dict(schema=SCHEMA, at=datetime.now(timezone.utc).isoformat(timespec='seconds'),
                                         **record), sort_keys=True) + '\n')
    except OSError:
        pass


def render(query, summary):
    lines = [f'dex find: "{query}" at {str(summary["commit"])[:8]} (advisory, never a gate)']
    if 'operationCoverage' in summary:
        lines.append('Static leads only. Behavioral equivalence remains unverified.')
    if 'anchor' in summary:
        for row in summary['rows']:
            edge = 'direct edge' if row['directEdges'] else 'no direct edge found'
            lines.append(f"   {row['path']} | {edge} | {row['entryContextCount']} entry contexts")
            for match in row['overlap']:
                lines.append(f"      {operation_label(match['peer'])} (origin line {match['origin']['line']})")
        for route in summary['supersession']:
            destination = route['successor']['path']
            lines.append(f"   Deprecated {route['predecessor']} delegates conditionally to "
                         f"{destination}:{route['successorDefinitionLine']} | {route['assessment']} | "
                         f"{route['consumerCount']} written uses | {route.get('fallbackBehavior','unknown')}")
        lines.append(f"   Supersession: {summary['supersessionCount']} recognized annotated guarded routes; absence not established.")
        for move in summary.get('declaredDataMoves', ()):
            targets = ', '.join(r['path'] for r in move['targetNamespaceContexts']) or 'no namespace context found'
            lines.append(f"   Declared data move {move['predecessor']} -> {move['target']} | "
                         f"{move['targetContextState']} | {targets} | ownership and retirement unverified")
        for group in summary['sharedWriters']:
            writers = ', '.join(f"{w['path']}:{w['sites'][0]['line']}" for w in group['writers'])
            lines.append(f"   {group['family']} shared key, {group['writerCount']} candidate writers | {group['coordination']} | {writers}")
        if written := summary.get('writtenOverlap'):
            for row in written['leads'] + written['reviewed']:
                peer = next(p for p in row['paths'] if p != summary['anchor']['path'])
                lines.append(f"   Written overlap: {peer} | {row['sharedWindows']} windows | {row['status']}")
                lines.append(f"      {row['nextStep']}")
            if written['omitted'] or written['reviewedOmitted']:
                lines.append("   More written overlap leads or reviews omitted (see --json).")
        lines.append(f"{summary['verdict']} | {summary['matches']} operation peers")
        return '\n'.join(lines)
    for number, row in enumerate(summary['rows'], 1):
        detail = f'{row["role"]}, {row["consumers"]} consumers, {row["tests"]} tests'
        lines.append(f'{number}. {row["hint"]:<7} {row["path"]}  ({detail})')
        for site in row.get('operations', []):
            lines.append('           ' + operation_label(site))
        if row['missing']:
            lines.append(f'           missing: {", ".join(row["missing"])}')
    if summary['definitions']:
        lines.append('Definitions named like your words:')
        lines += [f'   {d["path"]}:{d["line"]}  {d["text"]}' for d in summary['definitions']]
    advice = dict(REUSE='Inspect reuse candidates and verify their contracts.', EXTEND='Inspect extend candidates or named definitions before writing new code.',
                  CREATE='No reusable implementation identified; review related leads before creating.')
    lines.append(f'Suggestion: {summary["verdict"]}. {advice[summary["verdict"]]}')
    lines.append(f'Afterwards: dex find "{query}" --record reuse|extend|create [--path FILE]')
    return '\n'.join(lines)


def written_overlap_fallback(repo, view, path, limit, *, unlinked=False):
    """Reuse the existing bounded overlap leads only when operations give no lead."""
    from advisory_candidates import dependency_edges
    from leads import candidates, details, lead_evidence, rank
    snap, evidence = lead_evidence(repo, view.commit, 'duplicate-overlap', prefix=path)
    if (snap.commit, snap.tree) != (view.commit, view.tree):
        raise ValueError('Overlap and operation sources must describe the same snapshot')
    linked = dependency_edges(view, view.paths[path]) if unlinked else {}
    rows = [row for row in candidates(snap, evidence)
            if path in row['paths'] and all(p in view.paths for p in row['paths'])
            and not any(view.paths[p] in linked for p in row['paths'] if p != path)]
    rows.sort(key=lambda row: rank(row, view))
    active = [row for row in rows if row['status'] != 'PREVIOUSLY_REVIEWED']
    reviewed = [row for row in rows if row['status'] == 'PREVIOUSLY_REVIEWED']
    return dict(basis='EXACT_NORMALIZED_WINDOWS; not semantic redundancy',
                leads=[details(row, view, snap) for row in active[:limit]],
                reviewed=[details(row, view, snap) for row in reviewed[:limit]],
                omitted=max(0, len(active)-limit), reviewedOmitted=max(0, len(reviewed)-limit))

def operation_search(repo, args):
    from advisory_candidates import (annotated_data_moves, annotated_routes, entry_contexts,
                                     operation_peers, ownership_review, python_operations)
    from advisory_source import SourceInventory
    from checkout_discovery import CheckoutView
    from js_measurement import verified_flow_parser
    from snapshot import commit_coordinates, git

    configured = args.flow_parser or os.environ.get('DEX_TEST_PARSER') or git(
        repo, 'config', '--local', '--default', '', '--get', 'eveos.dexFlowParser').decode().strip()
    if not configured:
        raise ValueError('Operation search requires pinned Acorn via --flow-parser or eveos.dexFlowParser')
    parser = verified_flow_parser(configured)
    coverage = dict(parsed=0, unavailable=0, omittedSites=0, omittedSymbols=0, omittedUses=0)
    with SourceInventory(parser) as sensor:
        def observe(text, suffix, path, *, python=None):
            report = python_operations(python) if python else sensor.javascript(text, suffix, path, operations=True)
            if report['state'] != 'PARSED':
                coverage['unavailable'] += 1
                return {}
            coverage['parsed'] += 1
            coverage['omittedSites'] += report['omitted']
            sites = report['sites']
            tokens = []
            for site in sites:
                # Keep arbitrary identifiers and source strings out of the public evidence.
                operand = site.pop('operand', '')
                family = site.get('family', '')
                tokens.append(words(' '.join([site['operation'], family, family.lower(), operand])))
            coverage['omittedSymbols'] += report.get('symbolsOmitted',0)
            coverage['omittedUses'] += report.get('omittedUses',0)
            return dict(operations=sites, operationTerms=tokens,
                        uses=report.get('uses',[]) if args.like else [], published=report.get('published',[]),
                        symbols=annotated_routes(report,text) if args.like else [],
                        declaredDataMoves=annotated_data_moves(report,text) if args.like else [])
        view = CheckoutView(repo, args.ref, queries=[args.query] if args.query else [], operations=observe)
    if args.like:
        path = Path(args.like).as_posix()
        if path not in view.paths:
            raise ValueError('Expected a tracked repository-relative path')
        origin = view.paths[path]
        rows, total = operation_peers(view, origin, args.limit, unlinked=args.unlinked)
        review = ownership_review(view, origin, args.limit)
        leads = rows or review['supersession'] or review['declaredDataMoves'] or review['sharedWriters']
        summary = dict(commit=view.commit, **review, anchor=dict(**view.locate(origin),**entry_contexts(view,origin,args.limit)),
                       rows=rows, matches=total, unlinkedOnly=args.unlinked,
                       supersessionScope=dict(recognition='ANNOTATED_GUARDED_ROUTES_ONLY', absenceEstablished=False),
                       verdict='INVESTIGATE' if leads else 'UNKNOWN', definitions=[], terms=[])
        if not leads and view.rows[origin]['category'] in ('source-candidate', 'test-candidate'):
            overlap = written_overlap_fallback(repo, view, path, args.limit, unlinked=args.unlinked)
            summary['writtenOverlap'] = overlap
            if overlap['leads']:
                summary['verdict'] = 'INVESTIGATE'
    else:
        result = view.search(args.query, limit=max(10, args.limit * 3))
        for row in result['results']:
            row.update(view.describe(view.paths[row['path']], 1))
        summary = summarize(result, [], args.limit)
        for row in summary['rows']:
            facts = view.rows[view.paths[row['path']]]['advisory']
            matches = sorted(zip(facts.get('operations', ()), facts.get('operationTerms', ())),
                             key=lambda pair:-len(pair[1].intersection(result['capabilityTerms'])))
            row['operations'] = [site for site,terms in matches if terms.intersection(result['capabilityTerms'])][:args.limit]
    if commit_coordinates(repo, args.ref) != (view.commit, view.tree):
        raise ValueError('Requested ref changed during operation search')
    summary.update(tree=view.tree, operationCoverage=coverage, semanticEquivalenceEstablished=False,
                   evidence='STATIC_OPERATION_CANDIDATES', measurementCredit=False)
    return summary


def operation_label(site):
    label = site['operation']
    if 'bounds' in site:
        label += ' ' + str(site['bounds'])
    if 'family' in site:
        label += ' ' + site['family']
    return f"{label} at line {site['line']}"


def cli(args):
    repo = repo_root(args.repo)
    if args.unlinked and not args.like:
        raise ValueError('--unlinked requires --like PATH')
    if bool(args.like) == bool(args.query) or args.like and args.record:
        raise ValueError('Supply either a query or --like PATH')
    if not 1 <= args.limit <= 100:
        raise ValueError('Supply a limit between 1 and 100')
    if args.record:
        if args.ref != 'HEAD':
            raise ValueError('--record tracks the current checkout; use historical --ref for lookup only')
        if not args.no_log:
            log(repo, dict(kind='outcome', query=args.query, outcome=args.record, path=args.path))
        print(f'DEX_FIND_RECORDED {args.record} {args.path or ""}'.rstrip())
        return
    started = time.monotonic()
    if args.semantic or args.like or args.flow_parser:
        summary = operation_search(repo, args)
    else:
        result = search(repo, args.query, args.limit, ref=args.ref)
        defs = definitions(repo, result.get('capabilityTerms') or result.get('terms', []),
                           commit=result['commit'], preferred=[row['path'] for row in result['results']])
        summary = summarize(result, defs, args.limit)
    if not args.no_log:
        top = [row['path'] for row in summary['rows']]
        if not top and (written := summary.get('writtenOverlap')):
            origin = summary['anchor']['path']
            top = [next(p for p in row['paths'] if p != origin) for row in written['leads']]
        log(repo, dict(kind='query', query=args.query or args.like, head=summary['commit'], verdict=summary['verdict'],
                       seconds=round(time.monotonic() - started, 2), top=top))
    print(json.dumps(summary, sort_keys=True) if args.json else render(args.query or args.like, summary))
