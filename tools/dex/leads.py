"""A bounded investigation shortlist over existing committed-source DEX evidence."""
from collections import Counter, defaultdict
import ast
import json
import re
from pathlib import Path, PurePosixPath

from analyzer_evidence import LIMIT, Snapshot, duplicates, python_symbols, references, token_index
from analyzer_lanes import lane_coverage, test_runner
from duplicate_reviews import duplicate_review_evidence
from checkout_discovery import CheckoutView
from find import repo_root

COMMAND = 'leads'
DETAIL_LIMIT = 3
TEST = 'test-candidate'
KINDS = ('duplicate-overlap', 'test-lane-gap', 'python-symbol', 'fragmentation', 'supersession', 'capability-loss')


def arguments(sub):
    p = sub.add_parser(COMMAND, help='Advisory: prioritize engineering leads for investigation')
    p.add_argument('--repo', type=Path, help='Repository root (default: the current checkout)')
    p.add_argument('--ref', default='HEAD')
    p.add_argument('--prefix', help='Only leads involving this repository path or directory')
    p.add_argument('--kind', choices=KINDS)
    p.add_argument('--limit', type=int, default=5)
    p.add_argument('--json', action='store_true')


def overlap_evidence(snap, peers=None):
    """Join retained context to the existing duplicate analyzer, optionally reusing its rows."""
    peers = duplicates(snap) if peers is None else peers
    repairs = duplicate_review_evidence(snap, peers)
    findings = defaultdict(dict)
    for path, row in peers.items():
        findings[path]['duplicates'] = row
    for path, row in repairs.items():
        findings[path]['duplicate-remediation'] = row
    return findings

def lead_evidence(repo, ref, kind, *, prefix=None):
    """Read only the analyzer evidence used by the selected lead families."""
    snap = Snapshot(repo, ref)
    if prefix and not any(p == prefix or p.startswith(prefix + '/') for p in snap.by_path):
        raise ValueError('Expected a tracked file or directory at the requested snapshot')
    findings = defaultdict(dict)
    if kind in (None, 'duplicate-overlap', 'supersession'):
        findings.update(overlap_evidence(snap))
    if kind in (None, 'test-lane-gap', 'python-symbol'):
        occurrences = token_index(snap)
        if kind in (None, 'test-lane-gap'):
            refs = references(snap, occurrences)
            for path, row in test_runner(snap, refs, lane_coverage(snap)).items():
                findings[path]['test-runner'] = row
        if kind in (None, 'python-symbol'):
            for path, row in python_symbols(snap, occurrences).items():
                findings[path]['python-symbols'] = row
    return snap, findings


def local_definition_scope(tree):
    declarations = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
    counts = Counter(node.name for node in tree.body if isinstance(node, declarations))
    bindings = ast.Module(body=[node for node in tree.body if not isinstance(node, declarations)],
                          type_ignores=[])
    return bindings, counts


def local_written_calls(function, module_bindings, definitions):
    """Recognize direct call expressions in short wrappers, not their result contract."""
    from relationships import python_binding_obscured

    body = function.body[1:] if ast.get_docstring(function) is not None else function.body
    if len(body) == 1 and isinstance(body[0], ast.With):
        body = body[0].body  # e.g. a lock around a direct delegation; execution is not established.
    if (not 1 <= len(body) <= 2 or not isinstance(body[-1], ast.Return)
            or (len(body) == 2 and not isinstance(body[0], ast.Assign)) or function.decorator_list):
        return
    for node in body:
        value = node.value
        if isinstance(value, ast.Compare) and len(value.comparators) == 1:
            value = value.left
        if not (isinstance(value, ast.Call) and isinstance(value.func, ast.Name)):
            continue
        target = value.func.id
        if (target != function.name and definitions[target] == 1
                and not python_binding_obscured(function, target)
                and not python_binding_obscured(module_bindings, target)):
            yield dict(symbol=function.name, target=target, line=value.lineno, basis='WRITTEN_CALL_ONLY')


def python_symbol_hints(snap, path, names):
    """Summarize written delegation and compatibility declarations, never runtime use."""
    from relationships import python_delegation_sites

    text = snap.text.get(path)
    hints = dict(writtenDelegations=[], documentedCompatibility=[], sameFileCalls=[])
    if not text:
        return hints
    try:
        tree = ast.parse(text)
    except (ValueError, SyntaxError, RecursionError):
        return hints
    declarations = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
    module_bindings, definitions = local_definition_scope(tree)
    for node in tree.body:
        if not isinstance(node, declarations) or node.name not in names:
            continue
        doc = ast.get_docstring(node) or ''
        if re.match(r'^compatibility (?:hook|shim|alias|wrapper)\b', doc, re.I):
            hints['documentedCompatibility'].append(dict(symbol=node.name, line=node.lineno,
                                                         basis='DOCSTRING_DECLARATION_ONLY'))
        if not isinstance(node, ast.FunctionDef):
            continue
        hints['sameFileCalls'].extend(local_written_calls(node, module_bindings, definitions))
        if len(node.body) != 2:
            continue
        binding, returned = node.body
        if not (isinstance(binding, ast.ImportFrom) and binding.level == 0
                and binding.module and binding.module.isidentifier()
                and isinstance(returned, ast.Return) and isinstance(returned.value, ast.Call)):
            continue
        owner = PurePosixPath(path).with_name(binding.module + '.py').as_posix()
        if owner == path or owner not in snap.text:
            continue
        for caller, symbol, line in python_delegation_sites(snap.text[owner], text, binding.module):
            if caller == node.name and line == returned.value.lineno:
                hints['writtenDelegations'].append(dict(wrapper=caller, ownerPath=owner, ownerSymbol=symbol, line=line,
                                                        basis='WRITTEN_DELEGATION_ONLY'))
    return hints


def candidates(snap, evidence):
    pairs = {}
    for path, facts in evidence.items():
        category = snap.classes[path][1]
        if category not in ('source-candidate', TEST):
            continue
        runner = facts.get('test-runner', {})
        if runner.get('state') == 'NO_RUNNER' and path in snap.text:
            yield dict(kind='test-lane-gap', paths=[path], status='UNRESOLVED',
                       signal=runner['reason'],
                       nextStep='Verify the test contract and manual/dynamic entry points before wiring it.')
        symbols = facts.get('python-symbols', {})
        if category != TEST and symbols.get('unreferenced'):
            yield dict(kind='python-symbol', paths=[path], status='UNRESOLVED',
                       signal=symbols['basis'], symbols=symbols['unreferenced'],
                       candidateSymbols=symbols['unreferencedCount'],
                       nextStep='Check imports, dynamic use and external entry points before removing anything.',
                       **python_symbol_hints(snap, path, symbols['unreferenced']))
        for peer in facts.get('duplicates', {}).get('peers', ()):
            other = peer['path']
            if snap.classes[other][1] != category:
                continue
            key = tuple(sorted((path, other)))
            old = pairs.get(key)
            if old is None or ('review' not in old and 'review' in peer):
                pairs[key] = peer
    for paths, peer in pairs.items():
        review = peer.get('review')
        if review and review['state'].startswith('REVIEWED_'):
            status = 'PREVIOUSLY_REVIEWED'
        elif review and review['state'] == 'REVIEW_HISTORY_UNAVAILABLE':
            status = 'HISTORY_UNKNOWN'
        elif review:
            status = 'REASSESS'
        else:
            status = 'CANDIDATE'
        yield dict(kind='duplicate-overlap', paths=list(paths), status=status,
                   signal='Exact normalized windows overlap; contract equivalence not established.',
                   sharedWindows=peer['sharedWindows'], **({'review': review} if review else {}),
                   nextStep={
                       'PREVIOUSLY_REVIEWED': 'Consult the retained contract; no retest implied.',
                       'HISTORY_UNKNOWN': 'Review continuity is unverified, not known changed; check the bound contract.',
                       'REASSESS': 'Recheck the retained contract against the changed inputs.',
                       'CANDIDATE': 'Compare behavior, consumers, boundary cases and independent fallback contracts.',
                   }[status])


def rank(row, view):
    # Direct graph references prioritize potentially wider impact, not severity or runtime use.
    from cell_clauses import CRITICALITY_ORDER, criticality
    paths = row['paths']
    impact = len({edge['source'] for path in paths for edge in view.incoming[view.paths[path]]
                  if view.rows[edge['source']]['category'] == 'source-candidate'
                  and view.rows[edge['source']]['path'] not in paths})
    row['sourceConsumerCandidates'] = impact
    def _cat(p):
        idx = view.paths.get(p)
        if idx is None:
            return ''
        if isinstance(view.rows, dict):
            return view.rows.get(idx, {}).get('category', '')
        return view.rows[idx].get('category', '') if isinstance(idx, int) and idx < len(view.rows) else ''
    row.setdefault('criticality', min((criticality(p, _cat(p)) for p in paths),
                                      key=CRITICALITY_ORDER.__getitem__, default='STANDARD'))
    # The view already orders directly registered tests ahead of written references.
    # Read only the first test per subject; route availability is not behavioral coverage.
    tests = [test for path in paths for test in view.describe(view.paths[path], 1)['candidateTests']]
    route = ('REGISTERED_TEST_CANDIDATE' if any(t.get('registeredScripts') for t in tests) else
             'REGISTERED_REFERENCE_ONLY' if any(t.get('registeredTestReferences') for t in tests) else
             'NO_REGISTERED_TEST_LEAD')
    row['priorityTestRoute'] = route
    evidence_order = {'REASSESS': 0, 'HISTORY_UNKNOWN': 1, 'CANDIDATE': 2, 'UNRESOLVED': 3,
                      'PREVIOUSLY_REVIEWED': 4}
    # Equal estimated reach: prefer a concrete runnable verification route, then higher operational criticality.
    route_order = {'REGISTERED_TEST_CANDIDATE': 0, 'REGISTERED_REFERENCE_ONLY': 1, 'NO_REGISTERED_TEST_LEAD': 2}
    return (evidence_order[row['status']], -impact, route_order[route],
            CRITICALITY_ORDER.get(row['criticality'], 2), -row.get('sharedWindows', 0), paths)


def python_overlap_hints(snap, paths):
    """Locate exact named written definitions inside a reported Python overlap."""
    from advisory_source import SECRET_PATTERN, python_shape
    if len(paths) != 2 or any(not p.endswith('.py') or p not in snap.text for p in paths):
        return None
    definitions, scopes = [], []
    for path in paths:
        tree, _, _, _ = python_shape(snap.text[path])
        if tree is None:
            return None
        functions = [node for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))]
        bindings, counts = local_definition_scope(tree)
        scopes.append((bindings, counts))
        definitions.append({node.name: node for node in functions
                            if counts[node.name] == 1 and not SECRET_PATTERN.search(node.name)})
    a, b = definitions
    rows = []
    for name in sorted(a.keys() & b.keys()):
        identical = ast.dump(a[name], include_attributes=False) == ast.dump(b[name], include_attributes=False)
        row = dict(name=name, state='IDENTICAL_WRITTEN_AST' if identical else 'DIFFERENT_WRITTEN_AST',
                   lines={paths[0]: a[name].lineno, paths[1]: b[name].lineno})
        if identical:
            left = {call['target'] for call in local_written_calls(a[name], *scopes[0])}
            right = {call['target'] for call in local_written_calls(b[name], *scopes[1])}
            differing = [dict(name=target, lines={paths[0]: a[target].lineno, paths[1]: b[target].lineno},
                              basis='WRITTEN_CALL_ONLY')
                         for target in sorted(left & right & a.keys() & b.keys())
                         if ast.dump(a[target], include_attributes=False) != ast.dump(b[target], include_attributes=False)]
            if differing:
                row['differingWrittenCallees'] = differing
        rows.append(row)
    rows.sort(key=lambda row: (row['state'] != 'IDENTICAL_WRITTEN_AST', row['name']))
    identical = sum(row['state'] == 'IDENTICAL_WRITTEN_AST' for row in rows)
    return dict(basis='WRITTEN_FUNCTION_AST_ONLY', behavioralEquivalenceEstablished=False,
                identicalCount=identical, differentCount=len(rows) - identical,
                functions=rows[:LIMIT], omitted=max(0, len(rows) - LIMIT)) if rows else None


def details(row, view, snap):
    from relationships import bounded_written_calls

    sources, test_pools = [], []
    test_reasons = {}
    for path in row.get('review', {}).get('tests', ()):
        test_reasons.setdefault(path, set()).add('retained-review-reference')
    for path in row['paths']:
        desc = view.describe(view.paths[path], DETAIL_LIMIT)
        pool = [test['path'] for test in desc['candidateTests']]
        for test_path in pool:
            test_reasons.setdefault(test_path, set()).add('static-reference')
        if view.rows[view.paths[path]]['category'] == TEST:
            test_reasons.setdefault(path, set()).add('candidate-test-file')
            pool.insert(0, path)
        test_pools.append(pool)
        sources.append(dict(path=path, consumers=desc['consumers'],
                            registeredScripts=desc['registeredScripts'],
                            consumerCandidateCount=desc['counts']['consumers'],
                            candidateTests=desc['candidateTests'],
                            testCandidateCount=desc['counts']['tests']))
    reviewed = sorted(path for path, basis in test_reasons.items() if 'retained-review-reference' in basis)
    source_order = bounded_written_calls(test_pools, sum(map(len, test_pools)))
    ordered = list(dict.fromkeys([*reviewed, *source_order]))
    test_evidence = [dict(path=path, basis=sorted(test_reasons[path]), tracked=path in view.paths,
                          registeredScripts=view.scripts(path, DETAIL_LIMIT) if path in view.paths else [])
                     for path in ordered]
    function_hints = python_overlap_hints(snap, row['paths']) if row['kind'] == 'duplicate-overlap' else None
    return dict(row, sources=sources, investigationTests=ordered, testEvidence=test_evidence,
                **({'writtenPythonFunctions': function_hints} if function_hints else {}))


def overlap_summary(rows, evidence, prefix, *, limit=5):
    """Count current visible overlap leads and historical repair contexts separately."""
    overlaps = [row for row in rows if row['kind'] == 'duplicate-overlap']
    repairs = {}
    for facts in evidence.values():
        for review in facts.get('duplicate-remediation', {}).get('reviews', ()):
            paths = [*review['sources'], review['replacement']]
            if not prefix or any(p == prefix or p.startswith(prefix + '/') for p in paths):
                repairs[tuple(sorted(review['sources']))] = review
    pending = sorted((r for r in repairs.values() if not r['state'].startswith('REVIEWED_')),
                     key=lambda r: (r['state'] != 'REASSESS_CHANGED_INPUTS', sorted(r['sources'])))
    return dict(currentVisiblePairs=len(overlaps),
                currentStates=dict(Counter(row['status'] for row in overlaps)),
                historicalConsolidationContexts=len(repairs),
                historicalStates=dict(Counter(row['state'] for row in repairs.values())),
                pendingHistoricalReviews=pending[:limit],
                pendingHistoricalReviewOmitted=max(0, len(pending) - limit),
                scope='Visible same-category first-party overlap candidates and separate tracked repair contexts.',
                semanticRedundancyBurden=None)


def shortlist(snap, evidence, view, *, prefix=None, kind=None, limit=5):
    from cell_clauses import fragmentation_leads, supersession_leads
    from capability_continuity import capability_loss_leads
    if (snap.commit, snap.tree) != (view.commit, view.tree):
        raise ValueError('Lead sources must describe the same commit and tree')
    pool = list(candidates(snap, evidence))
    if kind in (None, 'fragmentation'):
        pool.extend(fragmentation_leads(snap, view))
    if kind in (None, 'supersession'):
        pool.extend(supersession_leads(snap, evidence, view))
    if kind in (None, 'capability-loss'):
        pool.extend(capability_loss_leads(snap.repo, snap))
    rows = [row for row in pool if (not kind or kind == row['kind'])
            and (not prefix or any(p == prefix or p.startswith(prefix + '/') for p in row['paths']))]
    rows.sort(key=lambda row: rank(row, view))
    reviewed = [row for row in rows if row['status'] == 'PREVIOUSLY_REVIEWED']
    active = [row for row in rows if row['status'] != 'PREVIOUSLY_REVIEWED']
    return dict(commit=snap.commit, tree=snap.tree, mode='ADVISORY_ONLY', qualification='NOT_ASSESSED',
                leadCounts=dict(Counter(row['kind'] for row in active)), omitted=max(0, len(active) - limit),
                leads=[details(row, view, snap) for row in active[:limit]],
                reviewedCount=len(reviewed), reviewed=[details(row, view, snap) for row in reviewed[:limit]],
                **({'overlapSummary': overlap_summary(rows, evidence, prefix, limit=limit)}
                   if kind in (None, 'duplicate-overlap') else {}),
                limitations='Bounded static candidates, not defect verdicts or an audit. '
                            'Consumer and test links are hints; no test was run.')


def render(report):
    lines = [f"DEX leads {report['commit'][:12]} (advisory, no tests run)"]
    for row in report['leads']:
        lines.append(f"{row['status']} | {row['kind']} | {' + '.join(row['paths'])}")
        signal = (f"{row['sharedWindows']} shared windows. " if 'sharedWindows' in row else '')
        if 'symbols' in row:
            signal += ', '.join(row['symbols'][:DETAIL_LIMIT]) + '. '
        lines.append('  ' + signal + row['signal'] + ' ' + row['nextStep'])
        if 'priorityTestRoute' in row:
            lines.append(f"  Priority: {row['sourceConsumerCandidates']} source consumer candidates; "
                         f"{row['priorityTestRoute']} (written route only, not coverage).")
        if functions := row.get('writtenPythonFunctions'):
            lines.append(f"  Same-name Python functions: {functions['identicalCount']} identical written AST, "
                         f"{functions['differentCount']} different; behavioral equivalence unverified.")
            for fn in functions['functions'][:DETAIL_LIMIT]:
                lines.append(f"    {fn['name']}: {fn['state']}")
                if differing := fn.get('differingWrittenCallees'):
                    lines.append("      Different written same-file callees: " +
                                 ', '.join(hint['name'] for hint in differing))
        for hint in row.get('writtenDelegations', [])[:DETAIL_LIMIT]:
            lines.append(f"  {hint['wrapper']} delegates in source to {hint['ownerPath']}:{hint['ownerSymbol']} "
                         f"(line {hint['line']}; check compatibility before retirement).")
        for hint in row.get('sameFileCalls', [])[:DETAIL_LIMIT]:
            lines.append(f"  {hint['symbol']} calls {hint['target']} in the same file "
                         f"(line {hint['line']}; behavior equivalence not established).")
        for hint in row.get('documentedCompatibility', [])[:DETAIL_LIMIT]:
            lines.append(f"  {hint['symbol']} is documented as compatibility code "
                         f"(line {hint['line']}; callers not established).")
        review_tests = [test['path'] for test in row['testEvidence']
                        if 'retained-review-reference' in test['basis']]
        if review_tests:
            lines.append('  Prior review fixtures (not rerun): ' + ', '.join(review_tests[:DETAIL_LIMIT]))
        other_tests = [path for path in row['investigationTests'] if path not in review_tests]
        if other_tests:
            lines.append('  Test leads: ' + ', '.join(other_tests[:DETAIL_LIMIT]))
        if not review_tests and not other_tests:
            lines.append('  No direct test lead found; check the listed paths at the same snapshot with '
                         f"dex.py impact --ref {report['commit']} --paths PATH [PATH ...].")
    if not report['leads']:
        if report.get('overlapSummary', {}).get('pendingHistoricalReviews'):
            lines.append('No current candidate leads surfaced; see pending historical reviews below.')
        else:
            lines.append('No actionable leads surfaced in this scope; this does not establish absence.')
    if report['omitted'] or report['reviewedCount']:
        lines.append(f"{report['omitted']} more leads | {report['reviewedCount']} previously reviewed pairs (see --json)")
    if overlap := report.get('overlapSummary'):
        current = ', '.join(f'{k}={v}' for k,v in sorted(overlap['currentStates'].items())) or 'none'
        historical = ', '.join(f'{k}={v}' for k,v in sorted(overlap['historicalStates'].items())) or 'none'
        lines.append(f"Overlap candidates: {overlap['currentVisiblePairs']} visible ({current}); "
                     f"{overlap['historicalConsolidationContexts']} historical repair contexts ({historical}). Not a health score.")
        for review in overlap['pendingHistoricalReviews']:
            lines.append(f"  Historical review: {review['state']} | {review['replacement']}")
            lines.append(f"    Reviewed contract: {review['contract']}")
            lines.append('    Prior fixtures (not rerun): ' + ', '.join(review['tests']))
            if changed := review.get('changedBoundPaths'):
                lines.append('    Changed since review: ' + ', '.join(changed))
            if missing := review.get('missingBoundPaths'):
                lines.append('    Missing now: ' + ', '.join(missing))
            if review['state'] == 'REVIEW_HISTORY_UNAVAILABLE':
                lines.append('    Verify continuity before deciding which fixtures need reassessment.')
            else:
                lines.append('    Recheck changed review inputs and affected prior fixtures.')
        if overlap['pendingHistoricalReviewOmitted']:
            lines.append(f"  {overlap['pendingHistoricalReviewOmitted']} more pending historical reviews.")
    return '\n'.join(lines)


def cli(args):
    if not 1 <= args.limit <= 100:
        raise ValueError('Supply a limit between 1 and 100')
    prefix = PurePosixPath(args.prefix.replace('\\', '/')).as_posix() if args.prefix else None
    if prefix and (PurePosixPath(prefix).is_absolute() or ':' in prefix or '..' in PurePosixPath(prefix).parts):
        raise ValueError('Expected a repository-relative prefix')
    repo = repo_root(args.repo)
    prefix = None if prefix == '.' else prefix
    snap, evidence = lead_evidence(repo, args.ref, args.kind, prefix=prefix)
    result = shortlist(snap, evidence, CheckoutView(repo, snap.commit),
                       prefix=prefix, kind=args.kind, limit=args.limit)
    print(json.dumps(result, sort_keys=True) if args.json else render(result))
