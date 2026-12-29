"""Read-only discovery at a Git commit without a prior scorecard or durable identities."""
from collections import Counter, defaultdict
from pathlib import PurePosixPath
import json
import math
from subprocess import CalledProcessError
import re
import uuid

from advisory_query import View
from advisory_source import python_shape, textual_facets, MAX_SYMBOLS, SECRET_PATTERN
from advisory_search import rank, terms
from advisory_benchmark import read_judgments, evaluate_judgments
from invalidation import plan
from awareness import build_graph
from asset_discovery import watchfusion_bundle_advice
from cell_review import require
from interconnectivity import build, context_index, KINDS
from impact_relationships import RelationshipInputs, TEST_ASSET_EDGE, advisory_review_graph
from impact_test_evidence import describe_candidate_tests, annotate_analyzer_test_dimensions
from ledger import seed
from relationships import JS_EXPORT
from role_obligations import SCRIPT, command_roles, explicit_targets
from snapshot import commit_coordinates, git, snapshot


# Classic scripts in EveOS often assign named functions to window namespaces.
# Never call these parser observations. Comments and examples can match too.
DECLARATION = re.compile(
    r'^\s*(?:(?:export\s+(?:default\s+)?)?(?:async\s+)?(?:function\s*\*?\s+|class\s+)([\w$]+)'
    r'|(?:export\s+)?(?:(?:const|var|let)\s+)?([\w$]+(?:\.[\w$]+)*)\s*=\s*'
    r'(?:async\s+)?(?:function\b|(?:\([^()]*\)|[\w$]+)\s*=>))', re.ASCII)


def script_symbols(text):
    symbols = []
    for line, content in enumerate(text.splitlines(), 1):
        match = DECLARATION.match(content) or JS_EXPORT.match(content)
        if match:
            name = next(item for item in match.groups() if item)
            if len(name) > 140 or SECRET_PATTERN.search(name):
                continue
            if len(symbols) == MAX_SYMBOLS:
                return symbols, 1
            symbols.append(dict(name=name, kind='lexical-script-candidate', line=line))
    return symbols, 0


# Keep the file vocabulary private. Only retain words supplied by the caller.
FILLER = frozenset('can does did since what that into when its both after up where have was do they this across '
                   'about my which them being through by an as with from before than been have based all has '
                   'and then reuse each another individual which current out their on if any his your were why '
                   'while must too still instead same there'.split())


def stems(words):
    return {w[:-1] if len(w)>4 and w.endswith('s') and not w.endswith('ss') else w
            for w in words if len(w)>2 and w not in FILLER}


def source_words(query):
    require(len(query)<=480 and 1<=len(terms(query))<=24, 'Supply 1 to 24 meaningful capability query terms')
    # An API token such as OpenSearch can appear as one lowercase wire value.
    return stems(terms(query)) | {word.lower() for word in re.findall(r'\b[A-Z][a-z]+[A-Z]\w+',query)}


class SourceMentions:
    """Supplement direct matches without conferring symbol or ownership credit."""
    def __init__(self, queries):
        self.requested = set().union(*(source_words(query) for query in queries))
        self.index = {}
        self.frequency = Counter()

    def observe(self, cid, category, suffix, text):
        if category not in ('source-candidate','script-candidate','test-candidate'):
            return
        if suffix not in ('.py','.js','.cjs','.mjs','.ts','.html','.css'):
            return
        words = stems(terms(text))
        hits = words & self.requested
        self.index[cid] = (len(words), hits)
        self.frequency.update(hits)

    def select(self, query):
        wanted = source_words(query)
        require(wanted<=self.requested,'Query outside the scanned term set')
        self.matches, self.bonuses = {}, {}
        for cid,(size,words) in self.index.items():
            found = words & wanted
            if len(found) < 2:
                continue
            # Downweight common words and long files. Do not let incidental
            # mentions outweigh a full filename or declaration match.
            weight = sum(max(0, math.log2(len(self.index)/(1+self.frequency[w]))) for w in sorted(found))
            self.bonuses[cid] = min(16, weight/(1+(size/200)**0.65))
            self.matches[cid] = found

    @staticmethod
    def focus(words): return words - FILLER or words
    def match(self, cid): return self.matches.get(cid, ())
    def bonus(self, cid): return self.bonuses.get(cid, 0)


def script_parents(commands):
    """Reverse only simple registered npm run calls. No shell interpretation."""
    parents=defaultdict(set)
    for name, command in commands.items():
        if not SCRIPT.fullmatch(name) or explicit_targets(command) is None:
            continue
        for part in command.split('&&'):
            match=re.fullmatch(r'npm(?:\.cmd)?\s+run\s+(?:--silent\s+)?([\w.:-]+)',part.strip(),re.ASCII)
            if match and not match[1].startswith('-') and match[1] in commands:
                parents[match[1]].add(name)
    return parents


def enclosing_scripts(parents, roots):
    seen=set(roots)
    todo=list(seen)
    while todo:
        for parent in parents[todo.pop()]:
            if parent not in seen:
                seen.add(parent)
                todo.append(parent)
    return sorted(seen-set(roots))


class CheckoutView:
    """Supply the existing capability ranker with graph-backed candidates only."""
    identify = View.identify
    context_id = View.context_id
    members = View.members
    relationship_rows = View.relationship_rows

    def search(self, query, *, prefix=None, context=None, limit=12):
        subset = self.members(self.context_id(context)) if context else self.rows
        self.mentions.select(query)
        return rank(self, query, subset, prefix, limit, mentions=self.mentions)

    def __init__(self, repo, ref, *, queries=(), operations=None):
        self.mentions = SourceMentions(queries)
        self.commit, self.tree, entries = snapshot(repo, ref)
        # Internal graph keys only. Never mint, persist or expose ledger identities.
        ids = {e.path: str(uuid.uuid5(uuid.NAMESPACE_URL, 'dex-lookup\0'+self.tree+'\0'+e.path)) for e in entries}
        draft = seed(self.commit, self.tree, entries, ids)
        self.paths = ids
        self.rows = {}
        self.incoming = defaultdict(list)
        self.outgoing = defaultdict(list)
        self.group_membership = defaultdict(list)
        facts = {}
        loads = RelationshipInputs()
        self.dependency_kinds = KINDS

        def observe(cid, entry, profile, text, roles):
            loads.observe(cid, entry, profile, text, roles, runtime=bool(operations))
            suffix = PurePosixPath(entry.path).suffix.lower()
            python = python_shape(text) if suffix == '.py' and (queries or operations) else None
            if operations and profile['category'] in ('source-candidate','script-candidate','test-candidate'):
                if suffix in ('.js','.mjs','.cjs'):
                    facts[cid] = operations(text, suffix, entry.path)
                elif python:
                    facts[cid] = operations(text, suffix, entry.path, python=python)
            if not queries:
                return
            self.mentions.observe(cid, profile['category'], suffix, text)
            routes, headings, omitted = textual_facets(text, suffix)
            symbols = []
            if suffix == '.py':
                _, _, symbols, extra = python
                omitted += extra
            elif suffix in ('.js', '.mjs', '.cjs'):
                symbols, extra = script_symbols(text)
                omitted += extra
            facts.setdefault(cid, {}).update(apiLiterals=routes, headings=headings, symbols=symbols,
                              truncated=bool(omitted), commands=[])

        if not queries and not operations:
            from dex_blob_cache import cached_checkout_graph
            graph, self.test_assets = cached_checkout_graph(repo, self.tree, 'plain', lambda: (build_graph(repo, self.commit, draft, None, observe=observe), loads.asset_tests(ids)))
        else:
            graph = build_graph(repo, self.commit, draft, None, observe=observe)
            if operations: graph, extra_kinds = loads.include_loads(graph); self.dependency_kinds = KINDS | extra_kinds
            self.test_assets = loads.asset_tests(ids)
        self.graph = graph
        self.contexts, self.memberships, self.context_cells, _ = context_index(build(graph, edge_kinds=self.dependency_kinds))
        for node in graph['nodes']:
            cid = node['id']
            self.rows[cid] = dict(node, revision=node['oid'], advisory=facts.get(cid, {}))
        for edge in graph['edges']:
            self.incoming[edge['target']].append(edge)
            self.outgoing[edge['source']].append(edge)
        for group in graph['groups']:
            for cid in group['ids']:
                self.group_membership[cid].append(group)
        self.registrations, self.command_stats = command_roles(repo, entries, graph)
        for role in self.registrations:
            facts_for_target = self.rows[role['targetId']]['advisory']
            facts_for_target.setdefault('commands', []).append(role['script'])
        self.commands = {}
        if self.registrations:
            # command_roles has verified the exact manifest, its size and keys.
            oid = self.rows[self.paths['package.json']]['revision']
            self.commands = json.loads(git(repo,'cat-file','blob',oid).decode('utf-8-sig'))['scripts']
        parents = script_parents(self.commands)
        self.enclosing = {cid:enclosing_scripts(parents,row['advisory']['commands'])
                          for cid,row in self.rows.items() if row['advisory'].get('commands')}
        self.coverage = dict(Counter(row['coverage'] for row in graph['nodes']))
        self.analyzer = graph['analyzerIdentity']

    def locate(self, cid):
        row = self.rows[cid]
        return {k: row[k] for k in ('path', 'revision', 'category', 'subsystem')}

    def result(self, **fields):
        return dict(commit=self.commit, tree=self.tree, evidence='COMMITTED_SOURCE_CANDIDATES',
                    graphAnalyzer=self.analyzer, coverage=self.coverage, commandCoverage=self.command_stats,
                    qualification='NOT_ASSESSED', **fields)

    def recheck(self, cid, limit):
        graph = advisory_review_graph(self.graph, self.rows, {cid})
        impact = plan(graph, graph, responsibility_rechecks=(cid,))
        direct = {edge['source'] for edge in self.incoming[cid]}
        others = sorted((item for item in impact['candidates'] if item['id'] != cid),
                        key=lambda item: (item['id'] not in direct, item['path']))
        tests = [item for item in others if self.rows[item['id']]['category'] == 'test-candidate']
        def summarize(items):
            return [dict(path=item['path'], reasons=item['reasons'],
                         **self.scripts_for(item['path'], limit))
                    for item in items[:limit]]
        return dict(trigger='RESPONSIBILITY_REVIEW_ONLY', completeness=impact['completeness'],
                    candidateCount=len(others), testCount=len(tests), tests=summarize(tests),
                    candidates=summarize(others), qualification=impact['qualification'])

    def scripts(self, path, limit): return sorted(set(self.rows[self.paths[path]]['advisory'].get('commands', [])))[:limit]
    def scripts_for(self, path, limit):
        return dict(registeredScripts=self.scripts(path,limit), enclosingScripts=self.enclosing.get(self.paths[path],[])[:limit])

    def script_targets(self, name, limit):
        direct, nested = set(), set()
        for cid, parents in self.enclosing.items():
            row = self.rows[cid]
            if name in row['advisory']['commands']:
                direct.add(row['path'])
            elif name in parents:
                nested.add(row['path'])
        paths=sorted(direct)+sorted(nested)
        return dict(script=name, directCount=len(direct), nestedCount=len(nested),
                    items=[dict(path=p, direct=p in direct, **self.scripts_for(p,limit)) for p in paths[:limit]],
                    omitted=max(0,len(paths)-limit), execution='NOT_ESTABLISHED')

    def describe(self, cid, limit):
        row = self.rows[cid]
        tests = defaultdict(set, ((test, {TEST_ASSET_EDGE}) for test in self.test_assets.get(row['path'], ())))
        for edge in self.incoming[cid]:
            source = self.rows[edge['source']]
            if source['category'] == 'test-candidate':
                tests[source['path']].add(edge['kind'])
        peers = defaultdict(set)
        for group in self.group_membership[cid]:
            for other in group['ids']:
                if other != cid:
                    peers[self.rows[other]['path']].add(group['kind'])
        ordered = sorted(peers, key=lambda p: ('exact-blob-candidate' not in peers[p], p))

        return dict(sourceCoverage=row['coverage'], hintsTruncated=row['advisory'].get('truncated'),
                    **self.scripts_for(row['path'], limit),
                    consumers=self.relationship_rows(cid, 'consumer', limit),
                    dependencies=self.relationship_rows(cid, 'dependency', limit),
                    candidateTests=describe_candidate_tests(self, tests, limit),
                    redundancyCandidates=[dict(path=p, reasons=sorted(peers[p])) for p in ordered[:limit]],
                    counts=dict(consumers=len(self.incoming[cid]), dependencies=len(self.outgoing[cid]),
                                tests=len(tests), peers=len(peers)))


def comparison_graph(repo, view):
    """Join endpoints on tracked paths only. No move or ledger continuity inference."""
    paths = {cid: row['path'] for cid,row in view.rows.items()}
    bindings = defaultdict(list)
    for role in view.registrations:
        name = role['script']
        bindings[role['targetId']].append((name, role['ordinal'], role['runtime'], view.commands[name]))
    for cid,names in view.enclosing.items():
        bindings[cid].extend((name,-1,'npm-run',None) for name in names)
    # Compare command values in memory. Never print arguments or use the whole
    # manifest revision to invalidate unrelated registered targets.
    return dict(view.graph,
                nodes=[dict(n, id=n['path'], bindings=sorted(bindings[n['id']])) for n in view.graph['nodes']],
                edges=[dict(e, source=paths[e['source']], target=paths[e['target']]) for e in view.graph['edges']],
                groups=[dict(g, ids=[paths[i] for i in g['ids']]) for g in view.graph['groups']])


_STAMP_CHUNK = re.compile(r'js/config/manifest/scripts\.parts/[0-9]{2}-[a-z0-9-]+\.js')
_STAMP_PAGE_TAG = re.compile(
    r"""[ \t]*<(?:script src=|link rel="stylesheet" href=)(["'])([a-zA-Z0-9_./-]+\.(?:js|css)\?v=[0-9a-f]{12})\1(?:></script>|>)[ \t]*""")
_STAMP_SUFFIX = re.compile(r'\?v=[0-9a-f]{12}$')


def cache_token_only(repo, path, old, new):
    """A literal committed difference hint, not a claim about generation or impact."""
    from manifest_observations import LITERAL
    if not old or not new or old['mode'] != '100644' or new['mode'] != '100644':
        return False
    if path != 'EveOS.html' and not _STAMP_CHUNK.fullmatch(path):
        return False
    rule = _STAMP_PAGE_TAG if path == 'EveOS.html' else LITERAL

    def body(text):
        kept = []
        for line in text.splitlines(keepends=True):
            match = rule.fullmatch(line.rstrip('\r\n'))
            end = match.end(2) if match and _STAMP_SUFFIX.search(match[2]) else None
            kept.append(line if end is None else line[:end-12]+'0'*12+line[end:])
        return ''.join(kept)

    try:
        oids = [old['oid'], new['oid']]
        if any(int(git(repo, 'cat-file', '-s', oid)) > 256*1024 for oid in oids):
            return False
        a, b = (git(repo, 'cat-file', 'blob', oid).decode('utf-8') for oid in oids)
    except (CalledProcessError, UnicodeError, ValueError, OSError):
        return False
    return a != b and body(a) == body(b)


def comparison(repo, prior, view, limit):
    before, after = (comparison_graph(repo, endpoint) for endpoint in (prior, view))
    impact = plan(before, after)
    old, new = ({n['path']:n for n in graph['nodes']} for graph in (before, after))
    def revision(node):
        return (node['oid'], node['mode']) if node else None
    def test(node):
        return node and node['category']=='test-candidate'
    def bounded(items):
        return dict(count=len(items), items=items[:limit], omitted=max(0,len(items)-limit))

    inputs = {path for path in old.keys()|new.keys() if revision(old.get(path)) != revision(new.get(path))
              or old[path]['bindings'] != new[path]['bindings']}
    direct = {edge['source'] for graph in (before,after) for edge in graph['edges'] if edge['target'] in inputs}
    def supporting_only(item):
        return item['reasons'] == ['supporting-evidence-impact-unverified']
    def priority(item):
        path = item['path']
        return (0 if path in inputs else 1 if path in direct else 2, path)

    changes, registrations, tests, indirect, removed, candidates = [], [], [], [], [], []
    for item in sorted(impact['candidates'], key=priority):
        path = item['path']
        a, b = old.get(path), new.get(path)
        reasons = item['reasons']
        record = dict(path=path, reasons=reasons, priorRevision=a and a['oid'], revision=b and b['oid'])
        if revision(a) != revision(b):
            kind = 'added' if not a else 'removed' if not b else 'modified'
            change = dict(record, change=kind, priorMode=a and a['mode'], mode=b and b['mode'])
            if cache_token_only(repo, path, a, b):
                change['changeDetail'] = 'asset-version-token-only'
            changes.append(change)
        if (a or {}).get('bindings', []) != (b or {}).get('bindings', []):
            registrations.append(dict(path=path, priorScripts=prior.scripts(path,limit) if a else [],
                                      registeredScripts=view.scripts(path,limit) if b else [],
                                      priorEnclosingScripts=prior.enclosing.get(prior.paths.get(path),[])[:limit],
                                      enclosingScripts=view.enclosing.get(view.paths.get(path),[])[:limit]))
            reasons.append('explicit-command-binding-changed')
        if test(b):
            if path in inputs or path in direct:
                relation = 'changed-input' if path in inputs else 'direct-reference'
                tests.append(dict(record, relation=relation, **view.scripts_for(path,limit)))
            else:
                indirect.append(record)
        elif test(a):
            removed.append(record)
        elif b:
            candidates.append(record)
    candidates.sort(key=lambda row: supporting_only(row) and row['path'] not in inputs|direct)
    return view.result(priorCommit=prior.commit, priorTree=prior.tree, priorCoverage=prior.coverage,
                       priorCommandCoverage=prior.command_stats, comparisonScope='TRACKED_PATH_ENDPOINTS_ONLY',
                       completeness=impact['completeness'], evidenceCarried=False, sourceChanges=bounded(changes),
                       registrationChanges=bounded(registrations), affectedTests=bounded(tests),
                       reviewOnlyTests=bounded(indirect), formerTests=bounded(removed),
                       recheck=dict(bounded(candidates), supportingEvidenceUnverifiedOnlyCount=sum(map(supporting_only,candidates))),
                       **watchfusion_bundle_advice(repo, new, limit, changed={row['path'] for row in changes}))


def lookup(args):
    require(args.scorecard_sha256 is None, 'A scorecard pin requires --scorecard')
    require(getattr(args, 'qualification_run', None) is None and getattr(args, 'flow_parser', None) is None,
            'Qualification and Markdown evidence require --scorecard')
    comparing = args.command=='compare-advisory'
    if comparing:
        require(all(value is None for value in (args.prior_scorecard, args.prior_sha256, args.prior_fixture_receipt,
                                                args.staged_preview)), 'Prior or staged evidence requires both scorecards')
    judgments = read_judgments(args.queries) if args.command == 'benchmark-advisory' else None
    queries = [case['query'] for case in judgments[1]] if judgments else []
    if args.command == 'find-capability':
        queries.append(args.term)
    view = CheckoutView(args.repo, args.ref, queries=queries)
    if comparing:
        prior = CheckoutView(args.repo, args.prior_ref)
        require(view.commit!=prior.commit, 'Prior commit must be a distinct ancestor')
        try:
            git(args.repo,'merge-base','--is-ancestor',prior.commit,view.commit)
        except CalledProcessError as exc:
            raise ValueError('Could not verify the prior commit as an ancestor') from exc
        result = comparison(args.repo, prior, view, args.limit)
    elif judgments:
        result = view.result(benchmark=evaluate_judgments(view.search, view.paths, args.limit, *judgments))
    elif args.command == 'find-capability':
        result = view.search(args.term, prefix=args.prefix, context=args.context, limit=args.limit)
        if args.term in view.commands and not args.prefix and not args.context:
            result['scriptTargets']=view.script_targets(args.term,args.limit)
        for item in result['results']:
            item.update(view.describe(view.identify(item['path']), min(args.limit, 5)))
    else:
        cid = view.identify(args.key)
        owner = view.rows[cid]['path']
        bundle = watchfusion_bundle_advice(args.repo, {p:view.rows[key] for p,key in view.paths.items()},
                                           args.limit, owner=owner)
        result = view.result(cell=view.locate(cid), recheck=view.recheck(cid, args.limit),
                             **view.describe(cid, args.limit), **bundle)
    if args.command in ('find-capability', 'advisory-cell'):
        from analyzer_evidence import attach
        attach(args, result, view.commit, None if args.command == 'find-capability' else owner)
        annotate_analyzer_test_dimensions(result)
    head, _ = commit_coordinates(args.repo)
    changes = git(args.repo, 'status', '--porcelain=v1', '-z', '--no-renames', '--untracked-files=normal')
    dirty = bool(changes)
    if comparing:
        require(commit_coordinates(args.repo, args.prior_ref)==(prior.commit,prior.tree), 'Prior reference changed during lookup')
    require(commit_coordinates(args.repo, args.ref) == (view.commit, view.tree), 'Reference changed during lookup')
    require(commit_coordinates(args.repo)[0] == head, 'HEAD changed during lookup')
    result.update(checkout=dict(head=head, sameCommit=head==view.commit, uncommittedChanges=dirty,
                               includesLocalEdits=False),
                  limitations='Committed files only. Candidate links, lexical matches and identical blobs do not '
                              'establish ownership, duplication, test execution or complete coverage.')
    return result
