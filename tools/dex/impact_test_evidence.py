"""Join scoped test leads to existing review, fixture and npm evidence for impact."""
from collections import defaultdict
import json

from duplicate_reviews import DUPLICATE_REVIEW_DATA, review_contexts
from impact_relationships import DECLARATION_EDGES, TEST_ASSET_EDGE, TEST_FACTORY_EDGE
from impact_test_references import TEST_EXPORT_EDGE
from qualification_evidence import CATALOG, catalog
from role_obligations import CAPTURE, SCRIPT, fixture_gate_command, registrations
from snapshot import git

TEXT_LIMIT = 1024 * 1024


def committed_text(repo, node):
    if not node or node['mode'] not in ('100644', '100755'):
        return None
    size = int(git(repo, 'cat-file', '-s', node['oid']))
    if not 0 < size <= TEXT_LIMIT:
        return None
    return git(repo, 'cat-file', 'blob', node['oid'])


def registered_test_references(edges, nodes, targets, scripts_for):
    # Written references/imports are leads, never proof of helper invocation.
    matches = defaultdict(dict)
    for edge in edges:
        if edge['kind'] not in ('test-reference-candidate', 'python-import-candidate', 'js-module-candidate'):
            continue
        referer, target = nodes[edge['source']], nodes[edge['target']]['path']
        if target in targets and referer['category'] == 'test-candidate':
            scripts = sorted(set(scripts_for(referer['path'])))
            if scripts:
                matches[target][referer['path']] = scripts
    return {target: [dict(path=path, registeredScripts=scripts)
                     for path, scripts in sorted(referers.items())]
            for target, referers in matches.items()}


def describe_candidate_tests(view, tests, limit):
    incoming = (edge for path in tests for edge in view.incoming[view.paths[path]])
    references = registered_test_references(incoming, view.rows, tests,
                                            lambda path: view.scripts(path, limit))
    direct = {p: bool(view.scripts(p, 1)) for p in tests}
    ordered = sorted(tests, key=lambda p: (not direct[p], not references.get(p), p))
    # Keep one indirect registered-runner lead visible when direct registrations
    # would consume the entire bounded preview. It remains a written reference.
    linked = next((p for p in ordered if not direct[p] and references.get(p)), None)
    if limit > 1 and linked is not None and linked not in ordered[:limit]:
        ordered.remove(linked)
        ordered.insert(1, linked)
    ordered = ordered[:limit]
    return [dict(path=p, relationships=sorted(tests[p]), **view.scripts_for(p, limit),
                 registeredTestReferences=references.get(p, [])[:limit]) for p in ordered]


def analyzer_test_dimensions(evidence):
    """Presentation only: separate route evidence from test behavior in the analyzer view."""
    runner = evidence.get('test-runner')
    if not isinstance(runner, dict):
        return None
    native = any(route.startswith('native-discover:')
                 for route in runner.get('writtenDiscoveryCandidates', ()))
    state = runner.get('state')
    registered = state == 'COVERED'
    registration = ('WRITTEN_TEST_ROUTE_CANDIDATE' if registered else
                    'NATIVE_DISCOVERY_CANDIDATE' if native else
                    'DOCUMENTED_REFERENCE_ONLY' if state == 'MANUAL_ONLY' else
                    'NO_RECOGNIZED_ROUTE' if state == 'NO_RUNNER' else 'UNRESOLVED')
    statements = evidence.get('statement-execution')
    observed = statements.get('observedStatements') if isinstance(statements, dict) else None
    observed = observed if type(observed) is int and observed >= 0 else None
    unknown = 'NOT_ESTABLISHED_BY_ANALYZER_VIEW'
    return dict(scope='ANALYZER_ADVISORY_ONLY', registration=registration,
                nativeDiscoveryCandidate=native,
                documentedReferenceReported=state == 'MANUAL_ONLY',
                reachability='WRITTEN_ROUTE_ONLY' if registered or native else unknown,
                execution=dict(state='BOUND_STATEMENTS_OBSERVED' if observed else unknown,
                               observedStatements=observed, testInvocation=unknown),
                targetCoverage=unknown, faultSensitivity=unknown, wholeClause='UNKNOWN')


def annotate_analyzer_test_dimensions(result):
    for item in result.get('results', [result]):
        evidence = item.get('analyzerEvidence', {})
        if dimensions := analyzer_test_dimensions(evidence):
            evidence['testVitalityEvidence'] = dimensions


def native_test_candidates(repo, by_path, subjects):
    """Discovered test paths are not native affected-selection triggers or execution. """
    from types import SimpleNamespace
    from analyzer_lanes import NATIVE_DISCOVERY_SOURCES, native_unittest_discovery

    tests = {p for p in subjects if p.endswith('.py') and by_path[p]['category'] == 'test-candidate'}
    if not tests:
        return {}
    texts = {}
    for path in NATIVE_DISCOVERY_SOURCES:
        raw = committed_text(repo, by_path.get(path))
        if raw is None:
            return {}
        try:
            texts[path] = raw.decode('utf-8-sig')
        except UnicodeDecodeError:
            return {}
    routes = native_unittest_discovery(SimpleNamespace(text=texts, by_path=by_path))
    return {p: routes[p] for p in tests & routes.keys()}


def test_discovery(repo, commit, graph, paths):
    nodes = {node['id']: node for node in graph['nodes']}
    by_path = {node['path']: dict(node, revision=node['oid']) for node in nodes.values()}
    subjects = paths & by_path.keys()
    matches = defaultdict(list)
    capture_fixtures = []
    for path, route in sorted(native_test_candidates(repo, by_path, subjects).items()):
        matches[path].append(dict(basis='NATIVE_DISCOVERY_CANDIDATE', subjects=[path], route=route))
    for edge in graph['edges']:
        subject, target = nodes[edge['target']], nodes[edge['source']]
        if (subject['path'] in subjects and target['category'] == 'test-candidate'
                and target['id'] != subject['id'] and edge['kind'] not in DECLARATION_EDGES):
            matches[target['path']].append(dict(basis='STATIC_CANDIDATE', subjects=[subject['path']],
                                                relationship=edge['kind']))

    for asset, tests in graph.get('testAssetCandidates', {}).items():
        if asset in subjects:
            for test in tests:
                matches[test].append(dict(basis='STATIC_CANDIDATE', subjects=[asset],
                                          relationship=TEST_ASSET_EDGE))

    for subject, tests in graph.get('browserFactoryTestCandidates', {}).items():
        if subject in subjects:
            for test, via in tests.items():
                matches[test].append(dict(basis='STATIC_CANDIDATE', subjects=[subject],
                                          relationship=TEST_FACTORY_EDGE, via=via))

    for subject, tests in graph.get('browserExportTestCandidates', {}).items():
        if subject in subjects:
            for test in tests:
                matches[test].append(dict(basis='STATIC_CANDIDATE', subjects=[subject],
                                          relationship=TEST_EXPORT_EDGE))

    if subjects:
        raw = committed_text(repo, by_path.get(DUPLICATE_REVIEW_DATA))
        for review, _, _ in review_contexts(repo, commit, by_path.keys(), raw, subjects=subjects):
            scope = sorted(subjects.intersection(review['sources'] + [review.get('replacement')]
                                                + review.get('dependencies', [])))
            for path in review['tests']:
                matches[path].append(dict(basis='HISTORICAL_BEHAVIORAL_REVIEW', subjects=scope,
                                          reviewState=review['state'], reviewedAt=review['reviewedAt'],
                                          contract=review['contract']))
        if committed_text(repo, by_path.get(CATALOG)) is not None:
            for name, policy in catalog(repo, commit).items():
                scope = sorted(subjects.intersection(policy['sources']))
                if scope:
                    wrapper = by_path.get(CAPTURE)
                    if (policy.get('collector') in ('node', 'python') and wrapper
                            and wrapper['mode'] in ('100644', '100755')
                            and by_path.get(policy['entry'], {}).get('mode') in ('100644', '100755')):
                        capture_fixtures.append((name, policy['entry']))
                    matches[policy['entry']].append(dict(basis='REGISTERED_FIXTURE_SCOPE', subjects=scope,
                                                          fixture=name, contract=policy.get('scope')))

    scripts = defaultdict(set)
    test_subjects = {path for path in subjects if by_path[path]['category'] == 'test-candidate'}
    if matches or test_subjects:
        manifest = by_path.get('package.json')
        raw = committed_text(repo, manifest)
        if raw:
            records, _ = registrations(raw, manifest, by_path)
            for record in records:
                scripts[nodes[record['targetId']]['path']].add(record['script'])
            if capture_fixtures:
                commands = json.loads(raw.decode('utf-8-sig')).get('scripts', {})
                for name, entry in capture_fixtures:
                    scripts[entry].update(script for script, command in commands.items() if SCRIPT.fullmatch(script)
                                          and fixture_gate_command(command, entry, name, True) == 'literal-capture-entry')

    # A changed test may have no incoming code-test edge: its own literal npm
    # registration is still a runnable lead, not coverage or affected gate credit.
    for path in sorted(test_subjects & scripts.keys()):
        if scripts[path]:
            matches[path].append(dict(basis='WRITTEN_TEST_SUBJECT_REGISTRATION', subjects=[path]))

    registered_references = registered_test_references(graph['edges'], nodes, matches,
                                                       lambda path: scripts.get(path, ()))
    documented = graph.get('documentedTestReferences', {})
    rows = [dict(path=path, tracked=path in by_path, registeredScripts=sorted(scripts[path]),
                 registeredTestReferences=registered_references.get(path, []),
                 documentedTestReferences=documented.get(path, []),
                 evidence=sorted(evidence, key=lambda item: (item['basis'], item['subjects'])))
            for path, evidence in matches.items()]
    rows.sort(key=lambda row: (not row['tracked'], not bool(row['registeredScripts']),
                               not any(item['basis'] == 'HISTORICAL_BEHAVIORAL_REVIEW'
                                       for item in row['evidence']), row['path']))
    return dict(state='LINKS_FOUND' if rows else 'UNKNOWN', currentCoverage='NOT_VERIFIED', tests=rows)
