"""Advisory Dead Code freshness over DEX's direct-suite statement population."""
from collections import Counter, defaultdict
import ast
import json
import os
import re
from pathlib import Path
import subprocess

from analyzer_evidence import Snapshot, local_receipts, python_symbols, references, replay_capture, token_index
from awareness import LIMIT, read_reason
from cell_review import canonical, require, sha, unique_fields
from flow_evidence import python_sites, written_function_span
from freshness_effects import verified_effects
import freshness_estimate
import execution_observations, freshness_share
from duplicate_reviews import DUPLICATE_REVIEW_DATA, review_contexts
from analyzer_lanes import lane_coverage, test_runner
from js_measurement import EXTENSIONS, verified_flow_parser
from qualification_capture import CATALOG, observation_paths
from review_pack_measurement import StatementUnits
from snapshot import batch_blobs, git, snapshot

BANDS = ('FULLY_FRESH', 'MAINTAINABLE', 'NEEDS_ACTION', 'RISK', 'PRACTICALLY_DEAD', 'UNKNOWN')
OUTSIDE = {'excluded-scope', 'generated-candidate', 'symlink', 'gitlink'}


def reading(sites, useful, dead):
    require(all(type(n) is int and n >= 0 for n in (sites, useful, dead)) and useful + dead <= sites,
            'Invalid statement population')
    unknown = sites - useful - dead
    result = dict(sites=sites, useful=useful, dead=dead, unknown=unknown, bounds=None,
                  evidenceCoverage=None, exact=None, band='UNKNOWN')
    if not sites:
        return result
    # Round lower and upper endpoints outwards. Integer counts determine the band.
    result.update(bounds=[(useful * 1_000_000 // sites) / 10000,
                          (1_000_000 - dead * 1_000_000 // sites) / 10000],
                  evidenceCoverage=(useful + dead) * 100 / sites)
    if not unknown:
        n = useful * 100
        result.update(exact=n / sites, band=(
            'FULLY_FRESH' if useful == sites else
            'MAINTAINABLE' if n >= 55 * sites else
            'NEEDS_ACTION' if n >= 50 * sites else
            'RISK' if n > 20 * sites else 'PRACTICALLY_DEAD'))
    return result


def unreachable_ordinals(measured):
    return {unit['ordinal'] for unit in measured['units'] if unit['observation'] == 'DIRECTLY_UNREACHABLE'}


def combine(measured, runtime, *, ordinals=None):
    dead = unreachable_ordinals(measured)
    hits = runtime.get('hits', set())
    sites = measured['sites']
    require(all(1 <= n <= sites for n in hits), 'Observation outside measured population')
    if ordinals is not None:
        require(all(1 <= n <= sites for n in ordinals), 'Function outside measured population')
        dead, hits, sites = dead & ordinals, hits & ordinals, len(ordinals)
    conflicts = hits & dead
    useful = (hits & runtime.get('effects', {}).keys()) - conflicts
    unreachable = dead - conflicts
    observed_only = hits - useful - conflicts
    unobserved = sites - len(useful | unreachable | observed_only | conflicts)
    return dict(reading(sites, len(useful), len(unreachable)),
                observed=len(hits), conflicts=sorted(conflicts),
                siteEvidence=dict(verifiedUseful=len(useful), directlyUnreachable=len(unreachable),
                                  observedUnverified=len(observed_only), unobservedUnknown=unobserved,
                                  conflicting=len(conflicts)))


def function_reading(name, span, measured, runtime):
    # Subset the exact file's existing inventory/evidence; preserve its ordinals.
    # The lexical span includes nested suites, not proof of function invocation.
    start, end = span
    ordinals = {unit['ordinal'] for unit in measured['units']
                if start <= unit['line'] <= unit['endLine'] <= end}
    return dict(name=name, scope='python-written-function-span', lines=[start, end],
                siteOrdinals=sorted(ordinals), measurementState=measured['state'],
                **combine(measured, runtime, ordinals=ordinals))


def collect_effects(snap, measured, runtime):
    """Keep independent fixture witnesses; a contradictory hit earns no credit."""
    unreachable = unreachable_ordinals(measured)
    witnesses = defaultdict(list)
    for capture, policy, cell, hits, receipt in runtime['controls']:
        proofs = verified_effects(snap, capture, policy, cell, measured['units'])
        matching = proofs.keys() & hits
        receipt['verifiedEffects'] = sorted(matching - unreachable)
        for n in matching:
            witnesses[n].append(dict(proofs[n], receiptSha256=receipt['sha256']))

    def order(witness):
        return (witness['kind'] != 'NECESSARY_FOR_TESTED_BEHAVIOR', canonical(witness))

    evidence = {n: sorted(rows, key=order) for n, rows in sorted(witnesses.items())}
    runtime['effects'] = {n: rows[0] for n, rows in evidence.items() if n not in unreachable}
    return evidence


def unchanged_capture_origin(snap, data, policy, histories):
    """Verify the registered footprint on every edge; do not relabel the receipt."""
    from historical_qualification_evidence import linear_changes

    original = data['commit']
    if original == snap.commit:
        return None
    require(policy.get('effectKind') == 'NECESSARY_FOR_TESTED_BEHAVIOR',
            'FRESHNESS_POLICY_LIMIT: Cross-revision capture is limited to reviewed behavioral fixtures')
    require(isinstance(original, str) and re.fullmatch(r'[0-9a-f]{40,64}', original),
            'FRESHNESS_INVALID_ORIGIN: Capture origin is not an exact Git commit')
    if original not in histories:
        _, tree, entries = snapshot(snap.repo, original)
        histories[original] = tree, {e.path:e for e in entries}, linear_changes(snap.repo, original, snap.commit)
    tree, prior, changed = histories[original]
    require(tree == data['tree'] and changed is not None, 'FRESHNESS_HISTORY_UNVERIFIED: Capture history is not continuous')
    points = data.get('environment', {}).get('statementPoints') is True
    known = observation_paths(policy, snap.by_path, points=points)
    prefix = policy.get('dependencyPrefix')
    require(known == observation_paths(policy, prior, points=points) and known <= prior.keys()
            and known <= snap.by_path.keys() and not known & changed
            and not (prefix and any(path.startswith(prefix) for path in changed)),
            'FRESHNESS_CHANGED_INPUTS: Capture inputs changed in history')
    for exact in (prior, snap.by_path):
        require(all(exact[p].mode in ('100644','100755') for p in known)
                and data['inputObjects'] == {p:[exact[p].mode, exact[p].oid] for p in known},
                'FRESHNESS_BINDING_MISMATCH: Capture bindings do not match the registered inputs')
    return original, tree


def observations(snap, paths, parser):
    results = defaultdict(lambda: dict(hits=set(), receipts=[], effects={}, controls=[]))
    policies = json.loads(snap.text[CATALOG], object_pairs_hook=unique_fields)['fixtures'] if CATALOG in snap.text else {}
    rejected, histories = {}, {}
    if parser:
        for raw, digest in local_receipts(snap, policies, paths, include_historical=True):
            try:
                header = json.loads(raw, object_pairs_hook=unique_fields)
                origin = unchanged_capture_origin(snap, header, policies[header['fixture']], histories)
                data = replay_capture(snap, raw, digest, policies, parser, origin=origin)
            except (OSError, ValueError, KeyError, TypeError, IndexError, subprocess.SubprocessError) as exc:
                reason = str(exc).partition(':')[0]
                rejected[digest] = reason if re.fullmatch(r'FRESHNESS_[A-Z_]{1,48}', reason) else 'CAPTURE_VALIDATION_REJECTED'
                continue
            for cell in data['cells']:
                row = results[cell['path']]
                hits = {int(key.removeprefix('statement-')) for key in cell['observed']}
                row['receipts'].append(dict(fixture=data['fixture'], sha256=digest, sites=sorted(hits),
                                            captureCommit=data['commit'], continuity=(
                                                'EXACT_INPUTS_UNCHANGED' if origin else 'CURRENT_CAPTURE')))
                row['hits'].update(hits)
                if data.get('contrasts'):
                    row['controls'].append((data, policies[data['fixture']], cell, hits, row['receipts'][-1]))
    return results, rejected


def measurements(snap, paths, parser):
    """Bound each parser request batch. The full tree never becomes one AST inventory."""
    for start in range(0, len(paths), 64):
        group = paths[start:start+64]
        eligible = []
        for path in group:
            entry = snap.by_path[path]
            reason = read_reason(entry, {'category': snap.classes[path][1]})
            extension = Path(path).suffix.lower()
            if extension not in EXTENSIONS | {'.py'}:
                reason = 'unsupported-language'
            elif extension != '.py' and not parser:
                reason = 'parser-unavailable'
            if reason:
                yield path, dict(sites=0, units=[], state=reason)
            else:
                eligible.append(entry)
        if not eligible:
            continue
        blobs = batch_blobs(snap.repo, eligible, LIMIT, lambda _, raw: raw)
        if parser:
            sensor = StatementUnits(parser)
            for entry in eligible:
                sensor.add(entry, blobs[entry.oid])
            yield from sensor.finish().items()
        else:
            for entry in eligible:
                try:
                    source = blobs[entry.oid].decode('utf-8-sig')
                    data = StatementUnits._report('python', python_sites(source, include_units=True))
                except UnicodeError:
                    data = dict(sites=0, units=[], state='nontext')
                yield entry.path, data


REEXPORT_LINE = re.compile(r"(from\s+\S+\s+import\s+.+|import\s+\S+.*|__all__\s*=.*|"
                           r"export\s+(\*|\{[^}]*\})\s+from\s+['\"][^'\"]+['\"];?|module\.exports\s*=\s*require\([^)]*\);?)")
COMMENT_STARTS = ('#', '//', '/*', '*', chr(34) * 3, chr(39) * 3)


def python_reexport_only(text):
    if 'import' not in text:
        return False
    try:
        nodes = ast.parse(text).body
    except (ValueError, SyntaxError):
        return False
    if (nodes and isinstance(nodes[0], ast.Expr) and isinstance(nodes[0].value, ast.Constant)
            and isinstance(nodes[0].value.value, str)):
        nodes = nodes[1:]
    has_import = False
    for node in nodes:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            has_import |= getattr(node, 'module', None) != '__future__'
        elif not (isinstance(node, ast.Assign) and len(node.targets) == 1
                  and isinstance(node.targets[0], ast.Name) and node.targets[0].id == '__all__'
                  and isinstance(node.value, (ast.List, ast.Tuple))
                  and all(isinstance(item, ast.Constant) and isinstance(item.value, str) for item in node.value.elts)):
            return False
    return has_import


def reexport_only(path, text):
    """A compatibility shim: nothing but imports or re-exports, plus comments."""
    if not text or not path.endswith(('.py', '.js', '.mjs', '.cjs')):
        return False
    if path.endswith('.py'):
        return python_reexport_only(text)
    code = [line.strip() for line in text.splitlines() if line.strip() and not line.strip().startswith(COMMENT_STARTS)]
    return bool(code) and all(REEXPORT_LINE.fullmatch(line) for line in code)


def lane_aware_references(snap, occurrences, paths):
    refs = references(snap, occurrences)
    coverage = lane_coverage(snap)
    covered, runners, manual, _ = coverage
    lanes = test_runner(snap, refs, coverage)
    invocations = freshness_estimate.documented_invocations(snap, paths, manual)
    entry = re.compile(r"^if __name__\s*==\s*['\"]__main__['\"]|require\.main\s*===\s*module|\A#!", re.M)
    return {path: dict(refs[path], laneCovered=path in covered or path in runners,
                       entryPoint=bool(entry.search(snap.text.get(path, ''))),
                       reexportOnly=reexport_only(path, snap.text.get(path)),
                       documentedInvocationDocuments=invocations.get(path, []),
                       **({'testRunner': lanes[path]} if path in lanes else {})) for path in paths}


def scope(snap, args):
    def relative(value):
        target = Path(value).as_posix().rstrip('/')
        require(target and not Path(target).is_absolute() and '..' not in Path(target).parts,
                'Use a repository-relative path')
        return target

    if args.file:
        paths = [relative(path) for path in args.file]
        require(len(paths) <= 64 and len(set(paths)) == len(paths), 'Select up to 64 distinct files')
        require(all(path in snap.by_path and snap.classes[path][1] not in OUTSIDE for path in paths),
                'An exact file is missing or outside first-party scope')
        return sorted(paths)
    target = relative(args.folder or args.path or '.')
    file = not args.folder and target in snap.by_path
    def selected(path):
        if file:
            return path == target
        return target == '.' or path.startswith(target + '/')
    paths = sorted(path for path in snap.by_path if selected(path) and snap.classes[path][1] not in OUTSIDE)
    require(paths, 'No first-party files in selection')
    return paths


def role_assessment(row, reviews, reference=None):
    # A cell may contain a fallback alongside ordinary code. Role context is not a score.
    contexts = []
    for review in reviews:
        role = review.get('roles', {}).get(row['path'])
        if role:
            contexts.append(dict(role=role, state=review['state'], contract=review['contract'],
                                 reviewedAt=review['reviewedAt'], tests=review['tests'], basis=review['basis']))
    prior = row.get('estimate', {}).get('priorBasis')
    reference = reference or {}
    if documents := reference.get('documentedInvocationDocuments'):
        contexts.append(dict(role='potential-dormant-or-on-demand', state='CANDIDATE',
                             basis='written-documentation-invocation', documents=documents[:LIMIT]))
    elif prior in ('manual-tool', 'manual-runner', 'documented-manual-test', 'template', 'compatibility-alias'):
        contexts.append(dict(role='potential-dormant-or-on-demand', state='CANDIDATE',
                             basis=prior))
    elif (reference.get('entryPoint') and not reference.get('laneCovered') and
          reference.get('referencingFiles', 0) <= reference.get('documentationFiles', 0)):
        contexts.append(dict(role='potential-dormant-or-on-demand', state='CANDIDATE', basis='standalone-entry-point'))
    return contexts


def report(args):
    snap = Snapshot(args.repo, args.ref)
    paths = scope(snap, args)
    span = None
    if args.function is not None:
        require(len(paths) == 1 and paths[0].endswith('.py'), 'Function reading requires one Python file')
        require(not (args.summary or args.worst is not None or args.lowest is not None or args.export_observations),
                'Function reading cannot be combined with summary, rankings or export')
        span = written_function_span(snap.text.get(paths[0], ''), args.function)
        require(span is not None, 'No unique supported written function or direct class method')
    configured = args.flow_parser or os.environ.get('DEX_TEST_PARSER') or git(
        snap.repo, 'config', '--local', '--default', '', '--get', 'eveos.dexFlowParser').decode().strip()
    parser = verified_flow_parser(configured) if configured else None
    runtime, rejected = observations(snap, set(paths), parser)
    shared = freshness_share.merge(runtime, snap, args.observations) if args.observations else None
    ambiguous_blobs = {}
    for path, hits in execution_observations.hits_for(snap.repo, snap, ambiguous=ambiguous_blobs).items():
        if path in paths:
            runtime[path]['hits'] |= hits
            runtime[path]['receipts'].append(dict(fixture='observed-runs', continuity='BLOB_OBSERVED', sites=sorted(hits)))
    occurrences = token_index(snap)
    symbols = python_symbols(snap, occurrences) if any(p.endswith('.py') for p in paths) else {}
    rows = []
    scoped = None
    for path, data in measurements(snap, paths, parser):
        actual = runtime[path]
        effect_witnesses = collect_effects(snap, data, actual)
        scores = combine(data, actual)
        if span is not None:
            scoped = function_reading(args.function, span, data, actual)
        symbol = symbols.get(path, {})
        evidence = dict(measurementSha256=sha(canonical(data)) if data['sites'] else None,
                        unreachable=data.get('witnesses', []), receipts=actual['receipts'],
                        effects=actual['effects'], effectWitnesses=effect_witnesses,
                        unusedCandidates=symbol.get('unreferenced', []),
                        unusedCandidateCount=symbol.get('unreferencedCount'),
                        topLevelDefinitions=symbol.get('topLevelDefinitions'))
        if path in ambiguous_blobs:
            evidence['unattributedBlobObservation'] = ambiguous_blobs[path]
        rows.append(dict(path=path, revision=snap.by_path[path].oid, draftIdentity=snap.identity(path)[0],
                         category=snap.classes[path][1], state=data.get('limitation') or data['state'],
                         evidence=evidence, **scores))
    rows.sort(key=lambda row: row['path'])
    references_by_path = lane_aware_references(snap, occurrences, paths)
    for row in rows:
        reference = references_by_path[row['path']]
        row['evidence']['referenceContext'] = {key: reference[key] for key in
            ('referencingFiles', 'documentationFiles', 'sample', 'basis', 'documentedInvocationDocuments')}
        if lane := reference.get('testRunner'):
            row['evidence']['testRunner'] = lane
    counts = Counter(r['band'] for r in rows)
    result = dict(schema='eveos.dex.freshness.v1', advisory='ADVISORY_ONLY', commit=snap.commit, tree=snap.tree,
                  scope='direct-suite-statement-sites', files=len(rows), excludedFromTree=sum(
                      c[1] in OUTSIDE for c in snap.classes.values()), rejectedReceipts=list(rejected), rejectedReceiptReasons=rejected,
                  distribution={key: counts[key] for key in BANDS}, states=dict(Counter(r['state'] for r in rows)),
                  totals={key:sum(r[key] for r in rows) for key in ('sites','useful','dead','unknown','observed')},
                  cellsObserved=sum(bool(r['observed']) for r in rows),
                  unattributedBlobFiles=sum('unattributedBlobObservation' in r['evidence'] for r in rows),
                  cellsWithBounds=sum(bool(r['sites']) for r in rows),
                  cellsWithVerdicts=sum(bool(r['useful'] or r['dead']) for r in rows),
                  estimate=freshness_estimate.annotate(rows, references_by_path), sharedObservations=shared)
    reviews = [review for review, _, _ in review_contexts(
        snap.repo, snap.commit, snap.by_path.keys(), snap.text.get(DUPLICATE_REVIEW_DATA), subjects=set(paths))]
    for row in rows:
        row['roleContext'] = role_assessment(row, reviews, references_by_path[row['path']])
    result['siteEvidence'] = {key: sum(r['siteEvidence'][key] for r in rows)
                              for key in ('verifiedUseful', 'directlyUnreachable', 'observedUnverified',
                                          'unobservedUnknown', 'conflicting')}
    if scoped is not None:
        result['functionReading'] = scoped
    if args.export_observations:
        result['exported'] = freshness_share.export(args.export_observations, snap.commit, runtime,
                                                    {p: snap.by_path[p].oid for p in paths})
    if args.lowest is not None:
        require(args.lowest > 0, 'Use a positive lowest count')
        rows = sorted((r for r in rows if 'estimate' in r), key=lambda r: (r['estimate']['percent'], r['path']))[:args.lowest]
        result['ranking'] = 'Lowest ESTIMATE first. Advisory; check the evidence level before acting.'
    if args.worst is not None:
        require(args.worst > 0, 'Use a positive worst count')
        # Include partial readings only when a confirmed dead site narrows their upper bound.
        rows = sorted((r for r in rows if r['dead'] or r['exact'] is not None),
                      key=lambda r: (-r['dead']/r['sites'], r['path']))[:args.worst]
        result['ranking'] = 'Lowest possible ceiling first, then path. Unbounded unknowns omitted.'
    if not args.summary:
        result['rows'] = rows
    return result


def arguments(sub):
    cmd = sub.add_parser('freshness', help='Advisory Dead Code readings for committed statement sites')
    cmd.add_argument('path', nargs='?', help='Repository-relative file or folder')
    selection = cmd.add_mutually_exclusive_group()
    selection.add_argument('--file', action='append', help='Exact repository file; repeat for a cohort')
    selection.add_argument('--folder')
    cmd.add_argument('--function', help='One written Python function or Class.method within a selected file')
    cmd.add_argument('--worst', type=int)
    cmd.add_argument('--lowest', type=int, help='Lowest estimated freshness first')
    cmd.add_argument('--observations', type=Path, help='Shared observations bundle to add')
    cmd.add_argument('--export-observations', type=Path, help='Write this checkout\'s observations bundle')
    cmd.add_argument('--repo', type=Path, default=Path.cwd())
    cmd.add_argument('--ref', default='HEAD')
    cmd.add_argument('--flow-parser', type=Path)
    cmd.add_argument('--summary', action='store_true', help='Omit file rows')
    cmd.add_argument('--json', action='store_true')


def cli(args):
    require(not (args.path and (args.file or args.folder)), 'Do not mix positional paths with --file or --folder')
    require(args.worst is None or args.lowest is None, 'Use --worst or --lowest, not both')
    result = report(args)
    if args.json:
        print(json.dumps(result, sort_keys=True))
        return
    print('DEX freshness', result['commit'], result['scope'], 'advisory', result['files'], 'files')
    for row in result.get('rows', []):
        value = f"{row['exact']:.4f}%" if row['exact'] is not None else 'UNKNOWN'
        bounds = ' .. '.join(f'{n:g}%' for n in row['bounds']) if row['bounds'] else row['state']
        print(row['path'], row['revision'], value, row['band'] if row['exact'] is not None else bounds,
              'useful/dead/unknown', f"{row['useful']}/{row['dead']}/{row['unknown']}", 'observed', row['observed'],
              *(('estimate', f"{row['estimate']['percent']:g}%", row['estimate']['band'], row['estimate']['evidenceLevel'])
                if 'estimate' in row else ()))
        if lane := row['evidence'].get('testRunner'):
            print('  Test lane:', lane['state'], lane['reason'])
        if blob := row['evidence'].get('unattributedBlobObservation'):
            print('  Blob observation not attributed:', blob['reason'], 'aggregate sites', blob['aggregateSites'])
    if 'functionReading' in result:
        fn = result['functionReading']
        print('Written function span:', fn['name'], *fn['lines'],
              'useful/dead/unknown', f"{fn['useful']}/{fn['dead']}/{fn['unknown']}",
              'observed', fn['observed'], 'bounds', fn['bounds'], 'not invocation evidence')
    totals = result['totals']
    print('Statement sites:', ' '.join(f'{key}={totals[key]}'
                                      for key in ('sites', 'useful', 'dead', 'unknown', 'observed')))
    print('Evidence partition:', ' '.join(f'{key}={value}' for key, value in result['siteEvidence'].items()))
    if result['unattributedBlobFiles']:
        print('Files with unattributed blob observations:', result['unattributedBlobFiles'])
    for row in result.get('rows', []):
        for role in row['roleContext']:
            print('Role context:', row['path'], role['role'], role['state'])
    print(f"Files with enumerated sites: {result['cellsWithBounds']}/{result['files']}; "
          f"files with at least one verified useful or dead site: {result['cellsWithVerdicts']}/{result['files']}.")
    print("File inventory states (enumeration only):", ' '.join(f'{key}={n}' for key,n in sorted(result['states'].items())), "\nObserved execution is not a usefulness verdict.")
    if totals['sites'] and totals['unknown'] == totals['sites']:
        print('No statement usefulness or dead-code verdict established in this scope.')
    print(' '.join(f'{key}={n}' for key, n in result['distribution'].items()),
          'rejected receipts', len(result['rejectedReceipts']), dict(Counter(result['rejectedReceiptReasons'].values())))
    est = result['estimate']
    print('ESTIMATE (not verified health)', ' '.join(f'{k}={n}' for k, n in sorted(est['distribution'].items())),
          'evidence', ' '.join(f'{k}={n}' for k, n in sorted(est['evidenceLevel'].items())), 'calibration', est['calibration'])
