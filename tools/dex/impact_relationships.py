"""Written load and source-value leads for impact, not shared assessment evidence."""
from collections import defaultdict
from pathlib import PurePosixPath
import posixpath
import re

from asset_discovery import resolve_asset
from manifest_observations import ASSET_OWNER, CHUNK_LOADER, ENTRY_PAGE, ScriptSources, boot_population, declarations
from relationships import JS

SOURCE_OWNER = re.compile(r'(?m)^window\.([A-Za-z_$][\w$]*)\s*=\s*String\.raw\u0060')
# Direct EveOS browser namespace object exports, not arbitrary global assignments.
NAMESPACE_OWNER = re.compile(r'(?m)^[ \t]*window\.(Eve[A-Z][\w$]*)[ \t]*=[ \t]*\{[ \t]*\r?$')
SOURCE_READ = re.compile(r'(?m)^\s*(?://[^\n]*\n|\*[^\n]*\n)|\bwindow\.([A-Za-z_$][\w$]*)')


NAMESPACE_EDGE = 'browser-namespace-value-candidate'
TEST_ASSET_EDGE = 'test-node-path-candidate'
DECLARATION_EDGES = {'script-manifest-candidate', 'html-script-candidate'}


LOCAL_NODE_PATH = re.compile(r"""^const path = require\((['"])(?:node:)?path\1\);$""", re.M)
NODE_PATH_EXPR = re.compile(
    r"""path\.(join|resolve)\(([A-Za-z_$][\w$]*)((?:,\s*(?:'[A-Za-z0-9_./ -]{1,160}'|"[A-Za-z0-9_./ -]{1,160}")){1,12})\)""")
CONST_PATH = re.compile(r'const ([A-Za-z_$][\w$]*)\s*=\s*(path\..*)\s*;')
PATH_SEGMENT = re.compile(r"""['"]([A-Za-z0-9_./ -]+)['"]""")


def written_test_assets(path, text):
    """Bounded lexical leads from exact Node path expressions, not runtime coverage."""
    if not LOCAL_NODE_PATH.search(text):
        return set()
    bases = {'__dirname': posixpath.dirname(path)}
    assets = set()
    for line in text.splitlines():
        binding = CONST_PATH.fullmatch(line)
        expr = NODE_PATH_EXPR.fullmatch(binding[2] if binding else line.strip().removesuffix(','))
        if not expr or expr[2] not in bases:
            continue
        segments = PATH_SEGMENT.findall(expr[3])
        if any(s.startswith('/') for s in segments):
            continue
        target = posixpath.normpath(posixpath.join(bases[expr[2]], *segments))
        if target == '..' or target.startswith('../'):
            continue
        if binding:
            bases[binding[1]] = target
        elif PurePosixPath(target).suffix.lower() in JS:
            assets.add(target)
    return assets


class PageScriptSources(ScriptSources):
    """Resolve ordinary relative src paths without relaxing manifest authority."""

    def __init__(self, page, text):
        self.page = page
        super().__init__(text.splitlines())

    def handle_starttag(self, tag, attrs):
        if tag == 'script' and len(attrs) == 1 and attrs[0][0] == 'src':
            value = attrs[0][1] or ''
            raw = value.split('?', 1)[0]
            if raw.startswith(('./', '../')) and re.fullmatch(r'[A-Za-z0-9_./-]+', raw):
                target = posixpath.normpath(posixpath.join(posixpath.dirname(self.page), raw))
                if target.startswith(('../', '/')) or target in ('..', '.'):
                    self.unsupported = True
                else:
                    # Root-relative for resolve_asset, but represented as a
                    # canonical repository path for the existing HTML parser.
                    start = len(self.sources)
                    super().handle_starttag(tag, [('src', target)])
                    self.sources[start:] = [
                        ('/' + p if p == target else p, valid) for p, valid in self.sources[start:]]
                    return
        super().handle_starttag(tag, attrs)


class RelationshipInputs:
    def __init__(self):
        self.pages = {}
        self.manifest = {}
        self.owners = defaultdict(set)
        self.namespace_owners = defaultdict(set)
        self.readers = defaultdict(set)
        self.test_assets = defaultdict(set)

    def observe(self, _cell, entry, profile, text, _roles, *, runtime=True):
        path = entry.path
        suffix = PurePosixPath(path).suffix.lower()
        if suffix in JS and profile['category'] == 'test-candidate':
            for asset in written_test_assets(path, text):
                if asset != path:
                    self.test_assets[asset].add(path)
        if not runtime:
            return
        if suffix == '.html':
            self.pages[path] = (ScriptSources(text.splitlines()) if path == ENTRY_PAGE
                                else PageScriptSources(path, text)).sources
        if path.startswith(CHUNK_LOADER.removesuffix('.js') + '.') or path in (
                CHUNK_LOADER, ASSET_OWNER):
            self.manifest[path] = text.splitlines()
        if suffix in JS and profile['category'] == 'source-candidate':
            writes = set(SOURCE_OWNER.findall(text))
            namespaces = set(NAMESPACE_OWNER.findall(text))
            reads = set(SOURCE_READ.findall(text)) - writes - namespaces - {''}
            for name in writes:
                self.owners[name].add(path)
            for name in namespaces:
                self.namespace_owners[name].add(path)
            for name in reads:
                self.readers[name].add(path)

    def load_edges(self, nodes, requested_namespace_owners=()):
        scripts = self.pages.get(ENTRY_PAGE, ())
        known = declarations(nodes, self.manifest, scripts=scripts)
        boot = boot_population(nodes, self.manifest, known, registered=scripts) if known else {}
        chunks = {p: row['assets'] for p, row in known.items() if row['kind'] == 'script-chunk'}
        chunks.update(boot.get('mixedScriptDeclarations', {}))
        for owner, targets in chunks.items():
            for target in targets:
                yield owner, target, 'script-manifest-candidate'

        for page, sources in self.pages.items():
            order = {}
            for ordinal, (value, usable) in enumerate(sources):
                if not usable or not value:
                    continue
                candidates, _ = resolve_asset(page, value, nodes)
                if len(candidates) != 1:
                    continue
                target, = candidates
                order.setdefault(target, ordinal)
                yield page, target, 'html-script-candidate'
            if page == ENTRY_PAGE:
                # Manifest scripts load after the direct bootstrap scripts.
                for owner in set(order) & chunks.keys():
                    for target in chunks[owner]:
                        order.setdefault(target, len(sources))
            for name, owners in self.owners.items():
                registered = owners & order.keys()
                if len(registered) == 1:
                    owner, = registered
                    for reader in self.readers[name] & order.keys():
                        if order[owner] <= order[reader]:
                            yield reader, owner, 'browser-source-value-candidate'

            # Namespace references are direct leads for the edited owner only.
            # Do not turn every globally named subsystem into a transitive web.
            for name, owners in self.namespace_owners.items():
                registered = (owners | self.owners.get(name, set())) & order.keys()
                if len(registered) != 1:
                    continue
                owner, = registered
                if owner not in owners or owner not in requested_namespace_owners:
                    continue
                for reader in self.readers[name] & order.keys():
                    if order[owner] <= order[reader]:
                        yield reader, owner, NAMESPACE_EDGE

    def include_loads(self, graph):
        """Retain both directions for comparison, without change-propagation pruning."""
        nodes = {row['path']:row for row in graph['nodes']}
        additions = []
        for source,target,kind in sorted(set(self.load_edges(nodes))):
            if source in nodes and target in nodes:
                additions.append(dict(source=nodes[source]['id'],target=nodes[target]['id'],kind=kind))
        return dict(graph, edges=graph['edges']+additions), {edge['kind'] for edge in additions}

    def asset_tests(self, paths):
        return {path: sorted(tests) for path, tests in self.test_assets.items() if path in paths}

    def project(self, graph, requested):
        nodes = {row['path']: row for row in graph['nodes']}
        declared = list(self.load_edges(nodes, requested))
        # Reaching a shared page or manifest through one registered script is
        # not equivalent to editing the whole page or manifest itself.
        boundaries = {nodes[source]['id'] for source, _, kind in declared
                      if source in nodes and source not in requested and kind in DECLARATION_EDGES}
        metadata = {row['id'] for path, row in nodes.items()
                    if row['category'] == 'documentation'
                    or (path.startswith('tools/dex/') and row['category'] == 'configuration')}
        edges = {(edge['source'], edge['target'], edge['kind']) for edge in graph['edges']
                 if edge['kind'] != 'documentation-reference-candidate'
                 and edge['target'] not in boundaries
                 and not (edge['kind'] == 'literal-reference-candidate' and edge['source'] in metadata)}
        edges.update((nodes[source]['id'], nodes[target]['id'], kind)
                     for source, target, kind in declared
                     if source in nodes and target in nodes
                     and (kind in DECLARATION_EDGES or nodes[target]['id'] not in boundaries))
        return dict(graph, testAssetCandidates=self.asset_tests(requested & nodes.keys()),
                    edges=[dict(source=source, target=target, kind=kind)
                           for source, target, kind in sorted(edges)])
