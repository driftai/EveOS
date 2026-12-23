"""Join scoped test leads to existing review, fixture and npm evidence for impact."""
from collections import defaultdict
import json

from duplicate_reviews import DUPLICATE_REVIEW_DATA, review_contexts
from impact_relationships import DECLARATION_EDGES, TEST_ASSET_EDGE, TEST_FACTORY_EDGE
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


def test_discovery(repo, commit, graph, paths):
    nodes = {node['id']: node for node in graph['nodes']}
    by_path = {node['path']: dict(node, revision=node['oid']) for node in nodes.values()}
    subjects = paths & by_path.keys()
    matches = defaultdict(list)
    capture_fixtures = []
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

    if subjects:
        raw = committed_text(repo, by_path.get(DUPLICATE_REVIEW_DATA))
        for review, _, _ in review_contexts(repo, commit, by_path.keys(), raw, subjects=subjects):
            scope = sorted(subjects.intersection(review['sources'] + [review.get('replacement')]))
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
    if matches:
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

    registered_references = defaultdict(set)
    for edge in graph['edges']:
        if edge['kind'] not in ('test-reference-candidate', 'python-import-candidate', 'js-module-candidate'):
            continue
        referer, target = nodes[edge['source']], nodes[edge['target']]['path']
        if (target in matches and referer['category'] == 'test-candidate'
                and scripts.get(referer['path'])):
            registered_references[target].add(referer['path'])

    rows = [dict(path=path, tracked=path in by_path, registeredScripts=sorted(scripts[path]),
                 registeredTestReferences=[
                     dict(path=referer, registeredScripts=sorted(scripts[referer]))
                     for referer in sorted(registered_references[path])],
                 evidence=sorted(evidence, key=lambda item: (item['basis'], item['subjects'])))
            for path, evidence in matches.items()]
    rows.sort(key=lambda row: (not row['tracked'], not bool(row['registeredScripts']),
                               not any(item['basis'] == 'HISTORICAL_BEHAVIORAL_REVIEW'
                                       for item in row['evidence']), row['path']))
    return dict(state='LINKS_FOUND' if rows else 'UNKNOWN', currentCoverage='NOT_VERIFIED', tests=rows)
