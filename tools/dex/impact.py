"""Read-only, draft-ID change impact for committed Git snapshots."""
import json
from pathlib import Path
import sys
from subprocess import CalledProcessError

import awareness
import interconnectivity
import invalidation
from impact_relationships import (DECLARATION_EDGES, DIRECT_ONLY_EDGES, PYTHON_SCRIPT_PATH_EDGE, RelationshipInputs,
                                  advisory_review_graph, test_runner_reference)
from impact_test_evidence import test_discovery
import living_identity
from snapshot import commit_coordinates, git

COMMAND = 'impact'
REVIEW_PREVIEW = 20


def arguments(sub):
    cmd = sub.add_parser(COMMAND, help='Preview affected draft cells and existing test gates')
    cmd.add_argument('--repo', type=Path, default=Path.cwd())
    inputs = cmd.add_mutually_exclusive_group(required=True)
    inputs.add_argument('--paths', nargs='+', metavar='PATH', help='Proposed changes relative to the Git root')
    inputs.add_argument('--range', metavar='A..B', help='Compare two committed endpoints')
    cmd.add_argument('--ref', help='Committed snapshot for --paths (default: HEAD)')
    cmd.add_argument('--json', action='store_true')


def normalize_paths(paths):
    result = set()
    for path in paths:
        path = path.replace('\\', '/').removeprefix('./')
        if not path or ':' in path or any(p in ('', '.', '..') for p in path.split('/')):
            raise ValueError(f'Expected a repository-relative file path: {path!r}')
        result.add(path)
    return sorted(result)


def load_graph(repo, commit, requested):
    ledger, _ = living_identity.derive(repo, commit)
    relationships = RelationshipInputs()
    graph = awareness.build_graph(repo, commit, ledger, None, observe=relationships.observe)
    return relationships.project(graph, requested)


def select_gates(paths, base):
    # Use the running tool's existing qualification rules; never load or run code from a requested Git ref.
    folder = str(Path(__file__).resolve().parents[1] / 'qualification')
    sys.path.insert(0, folder)
    try:
        from eveos_timed_qualification import affected_plan_for_files
        gates, _ = affected_plan_for_files(paths, base)
    finally:
        sys.path.pop(0)
    return gates


def report(repo, *, paths=None, revision_range=None, ref=None):
    if (paths is None) == (revision_range is None):
        raise ValueError('Choose either --paths or --range')
    if revision_range is not None:
        if ref is not None:
            raise ValueError('--ref requires --paths; --range already selects both endpoints')
        pieces = revision_range.split('..')
        if len(pieces) != 2 or not all(pieces) or pieces[1].startswith('.'):
            raise ValueError('Expected a two-endpoint Git range A..B')
        (base, base_tree), (head, head_tree) = (commit_coordinates(repo, endpoint) for endpoint in pieces)
        # With rename detection off, both endpoints of a move are selected for gates.
        raw = git(repo, 'diff', '--name-only', '--no-renames', '-z', base, head, '--')
        inputs = sorted(path.decode('utf-8') for path in raw.split(b'\0') if path)
    else:
        head, head_tree = commit_coordinates(repo, 'HEAD' if ref is None else ref)
        base, base_tree = head, head_tree
        inputs = normalize_paths(paths)
    requested = set(inputs)
    new = load_graph(repo, head, requested)
    old = new if base == head else load_graph(repo, base, requested)
    old_nodes, new_nodes = (invalidation.index(graph) for graph in (old, new))
    changed = {i for nodes in (old_nodes, new_nodes) for i, row in nodes.items() if row['path'] in requested}
    proposal = revision_range is None
    old_inputs = advisory_review_graph(old, old_nodes, changed)
    new_inputs = old_inputs if old is new else advisory_review_graph(new, new_nodes, changed)
    plan = invalidation.plan(old_inputs, new_inputs, responsibility_rechecks=changed if proposal else ())
    old_context = interconnectivity.build(old_inputs)
    new_context = old_context if old is new else interconnectivity.build(new_inputs)
    contexts = interconnectivity.context_review(old_context, new_context, changed | set(plan['changedIds']))

    def cell(i):
        before, after = old_nodes.get(i), new_nodes.get(i)
        return dict(id=i, path=(after or before)['path'], priorPath=before['path'] if before else None,
                    currentPath=after['path'] if after else None)

    rows = sorted(map(cell, changed), key=lambda row: (row['path'],row['id']))
    matched = {p for row in rows for p in (row['priorPath'], row['currentPath'])}
    candidates = [
        dict(cell(row['id']), relationshipKinds=[r.removeprefix('dependent:') for r in row['reasons']
                                                 if r.startswith('dependent:')],
             reasons=row['reasons'])
        for row in plan['candidates'] if row['id'] not in changed
    ]
    direct_edges = {}
    for side, graph in (('before', old), ('after', new)):
        for edge in graph['edges']:
            if edge['target'] in changed:
                key = (edge['target'], edge['source'], edge['kind'])
                direct_edges.setdefault(key, []).append(side)
    relationships = [dict(changedId=target, consumerId=source, kind=kind, endpoints=sides)
                     for (target, source, kind), sides in sorted(direct_edges.items())]
    # Written namespace and path references are direct leads, not transitive invalidators.
    by_consumer = {row['id']: row for row in candidates}
    for edge in relationships:
        consumer = edge['consumerId']
        if edge['kind'] not in DIRECT_ONLY_EDGES or consumer in changed:
            continue
        if consumer not in by_consumer:
            by_consumer[consumer] = dict(cell(consumer), relationshipKinds=[], reasons=[])
            candidates.append(by_consumer[consumer])
        row = by_consumer[consumer]
        kind = edge['kind']
        if kind not in row['relationshipKinds']:
            row['relationshipKinds'].append(kind)
            row['reasons'].append('dependent:' + kind)

    # Keep literal runner/registration references separate from dependency
    # propagation. A test reached through a helper still exposes its runner leads.
    reached = changed | {row['id'] for row in candidates if row['relationshipKinds']}
    runner_refs = {}
    for side, graph, nodes in (('before', old, old_nodes), ('after', new, new_nodes)):
        for edge in graph['edges']:
            if edge['target'] in reached and test_runner_reference(edge, nodes):
                key = nodes[edge['source']]['path'], nodes[edge['target']]['path']
                runner_refs.setdefault(key, []).append(side)
    runner_refs = [dict(path=source, testPath=target, endpoints=sides,
                        basis='WRITTEN_TEST_REFERENCE_ONLY')
                   for (source, target), sides in sorted(runner_refs.items())]

    # Qualification remains advisory: the selector receives both Git path endpoints
    # and what the existing invalidation planner identifies as a potential dependent.
    gate_inputs = sorted(requested | {row['path'] for row in candidates
                                     if set(row['relationshipKinds']) - DECLARATION_EDGES - {PYTHON_SCRIPT_PATH_EDGE}})
    gates = select_gates(gate_inputs, base)
    direct_gates = gates if gate_inputs == sorted(requested) else select_gates(sorted(requested), base)
    result = dict(schema='eveos.dex.impact.v1', base=base, baseTree=base_tree, head=head, headTree=head_tree, draftIdentity='DRAFT_NOT_ISSUED',
                mode='PROPOSED_PATHS' if proposal else 'COMMITTED_ENDPOINTS', changedPaths=inputs,
                changedCells=rows, unresolvedPaths=sorted(requested - matched), affectedCells=candidates,
                directRelationships=relationships, testRunnerReferences=runner_refs, contextReview=contexts,
                gateInputPaths=gate_inputs, gateRules='CURRENT_TOOLING', gates=gates, directGates=direct_gates,
                testDiscovery=test_discovery(repo, head, new, requested),
                qualification='NOT_QUALIFIED', completeness='UNPROVEN')
    if old is not new:
        removed = {node['path'] for node in old_nodes.values()
                   if node['category'] == 'source-candidate' and node['path'] in requested}
        removed.difference_update(node['path'] for node in new_nodes.values())
        if removed:
            result['priorTestDiscovery'] = dict(test_discovery(repo, base, old, removed), revision=base)
    return result


def render_test_discovery(discovery, title):
    tests = discovery['tests']
    print(f"{title}: {discovery['state']} (current coverage not verified)")
    for row in tests[:5]:
        basis = sorted({item['basis'] + ('/' + item['reviewState'] if 'reviewState' in item else '')
                        for item in row['evidence']})
        scripts = ', '.join(row['registeredScripts']) or 'no direct npm registration found'
        print(f"  Test lead: {row['path']} | {scripts} | {', '.join(basis)}")
        for hint in row['evidence']:
            if hint['basis'] == 'NATIVE_DISCOVERY_CANDIDATE':
                print(f"    {hint['route']} (discovery only; affected gate selection not established)")
        docs = row.get('documentedTestReferences', [])
        for doc in docs[:2]:
            print(f"    Documentation reference: {doc} (not a registered or verified test route)")
        if len(docs) > 2:
            print(f"    {len(docs) - 2} more documentation references (see --json)")
        references = row['registeredTestReferences']
        for reference in references[:2]:
            lanes = ', '.join(reference['registeredScripts'])
            print(f"    Mentioned by registered test: {reference['path']} | {lanes} (invocation unverified)")
        if len(references) > 2:
            shown = {lane for ref in references[:2] for lane in ref['registeredScripts']}
            extra = sorted({lane for ref in references[2:] for lane in ref['registeredScripts']} - shown)
            lanes = ', '.join(extra[:3]) or 'no additional lanes'
            suffix = f" (+{len(extra) - 3} other lanes)" if len(extra) > 3 else ''
            print(f"    {len(references) - 2} more registered-test references (invocation unverified); additional lanes: {lanes}{suffix} (see --json)")
    if len(tests) > 5:
        print(f"  {len(tests) - 5} more test links (see --json)")


def cli(args):
    try:
        result = report(args.repo, paths=args.paths, revision_range=args.range, ref=args.ref)
    except CalledProcessError as error:
        raise ValueError('Could not read Git endpoints or plan the existing test gates') from error
    if args.json:
        print(json.dumps(result, sort_keys=True))
        return
    print(f"DEX impact {result['base'][:12]}..{result['head'][:12]} (draft IDs; advisory)")
    for row in result['changedCells']:
        prior, current = row['priorPath'], row['currentPath']
        label = row['path'] if prior == current else f"{prior or '(new)'} -> {current or '(deleted)'}"
        print(f"  Changed: {row['id']}  {label}")
    for path in result['unresolvedPaths']:
        print(f"  No snapshot cell: {path}")
    print("Changed-path gate selection (native tooling preview):")
    for gate in result['directGates']:
        print(f"  Gate:    {gate['label']}  {' '.join(gate['argv'])}")
    if result['gates'] != result['directGates']:
        print("Graph-expanded advisory selection (candidate dependencies, not the native plan):")
        for gate in result['gates']:
            print(f"  Gate:    {gate['label']}  {' '.join(gate['argv'])}")
    print(f"Review candidates: {len(result['affectedCells'])}")
    for row in result['affectedCells'][:REVIEW_PREVIEW]:
        print(f"  Review:  {row['id']}  {row['path']}  {', '.join(row['reasons'])}")
    if len(result['affectedCells']) > REVIEW_PREVIEW:
        print(f"  {len(result['affectedCells']) - REVIEW_PREVIEW} more candidates (see --json)")
    print(f"Context review: {len(result['contextReview']['reviewContexts'])} candidate contexts")
    render_test_discovery(result['testDiscovery'], 'Test discovery')
    for row in result['testRunnerReferences'][:5]:
        print(f"  Written runner reference (invocation unverified): {row['path']} -> {row['testPath']}")
    if len(result['testRunnerReferences']) > 5:
        print(f"  {len(result['testRunnerReferences']) - 5} more runner references (see --json)")
    if prior := result.get('priorTestDiscovery'):
        render_test_discovery(prior, f"Prior test discovery at {prior['revision'][:12]} (historical links only)")
