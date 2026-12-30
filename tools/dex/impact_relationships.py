"""Written load and source-value leads for impact, not shared assessment evidence."""
import ast
from collections import defaultdict
from pathlib import PurePosixPath
import posixpath
import re

from asset_discovery import extract, resolve_asset
from impact_test_references import BrowserExportInputs, written_test_assets
from manifest_observations import ASSET_OWNER, CHUNK_LOADER, ENTRY_PAGE, ScriptSources, boot_population, declaration_lines, declarations
from relationships import JS, python_binding_obscured

SOURCE_OWNER = re.compile(r'(?m)^window\.([A-Za-z_$][\w$]*)\s*=\s*String\.raw\u0060')
# Direct EveOS browser namespace object exports, not arbitrary global assignments.
NAMESPACE_OWNER = re.compile(r'(?m)^[ \t]*window\.(Eve[A-Z][\w$]*)[ \t]*=[ \t]*\{[ \t]*\r?$')
SOURCE_READ = re.compile(r'(?m)^\s*(?://[^\n]*\n|\*[^\n]*\n)|\bwindow\.([A-Za-z_$][\w$]*)')


NAMESPACE_EDGE = 'browser-namespace-value-candidate'
TEST_ASSET_EDGE = 'test-node-path-candidate'
TEST_FACTORY_EDGE = 'test-browser-factory-call-candidate'
# Exact classic-script member spelling only; shared namespace names alone are not evidence.
FACTORY_MEMBER = r'(Eve[A-Z][\w$]*(?:\.[A-Za-z_$][\w$]*){1,3})'
FACTORY_DEF = re.compile(r'(?m)^[ \t]*window\.' + FACTORY_MEMBER + r'[ \t]*=[ \t]*(?:async[ \t]+)?function\b')
FACTORY_CALL = re.compile(r'(?m)^[ \t]*(?:const[ \t]+[A-Za-z_$][\w$]*[ \t]*=[ \t]*)?window\.'
                          + FACTORY_MEMBER + r'[ \t]*\(')
FACADE_INIT = re.compile(r'(?m)^[ \t]*window\.([A-Za-z_$][\w$]*)\s*=\s*window\.\1\s*\|\|\s*\{\s*\}\s*;')
FACADE_METHOD = r'(?m)^(?P<indent>[ \t]*){owner}\.([A-Za-z_$][\w$]*)\s*=\s*(?:async\s+)?function\b[^\r\n]*\{{\r?\n([\s\S]*?)^(?P=indent)\}};'
FACADE_CALL = r'''(?m)^{indent}(?: {{2}}| {{4}}|\t)if\s*\(\s*typeof\s+this\.([A-Za-z_$][\w$]*)\s*===\s*['"]function['"]\s*\)\s*\{{\s*this\.\1\s*\('''
FACADE_EDGE = 'browser-facade-member-call-candidate'
SCRIPT_LIST_EDGE = 'browser-script-list-candidate'
PYTHON_SCRIPT_PATH_EDGE = 'python-rooted-script-path-candidate'
DIRECT_ONLY_EDGES = {NAMESPACE_EDGE, PYTHON_SCRIPT_PATH_EDGE, FACADE_EDGE}
HTML_STYLE_EDGE = 'html-stylesheet-candidate'
CSS_ASSET_EDGE = 'css-stylesheet-asset-candidate'
STYLE_MANIFEST_EDGE = 'stylesheet-manifest-candidate'
WORKER_SCRIPT_EDGE = 'worker-import-script-candidate'
DECLARATION_EDGES = {'script-manifest-candidate', 'html-script-candidate', SCRIPT_LIST_EDGE,
                     HTML_STYLE_EDGE, CSS_ASSET_EDGE, STYLE_MANIFEST_EDGE, WORKER_SCRIPT_EDGE}


def metadata_reference(edge, nodes):
    source = nodes[edge['source']]
    return (edge['kind'] == 'documentation-reference-candidate'
            or (edge['kind'] == 'literal-reference-candidate'
                and (source['category'] == 'documentation'
                     or (source['path'].startswith('tools/dex/') and source['category'] == 'configuration'))))


def test_runner_reference(edge, nodes):
    # A literal path naming a test can be a runner or a registration/policy
    # record. It does not imply that code importing the record depends on the test.
    return (edge['kind'] == 'literal-reference-candidate'
            and nodes[edge['target']]['category'] == 'test-candidate'
            and nodes[edge['source']]['category'] != 'test-candidate')



def advisory_review_graph(graph, nodes, changed):
    """Conservative transitive code-review projection, not a change to native invalidation."""
    return dict(graph, edges=[edge for edge in graph['edges'] if edge['kind'] not in DIRECT_ONLY_EDGES
                              and not metadata_reference(edge, nodes)
                              and (edge['source'] in changed or not test_runner_reference(edge, nodes))])


def written_python_script_paths(text):
    """Literal path assembly with a written imported project-root helper, not execution."""
    if 'os.path.join' not in text or 'project_root' not in text or len(text) > 262144:
        return ()
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError):
        return ()
    imports = [n for n in tree.body if isinstance(n, ast.Import)
               and any(a.name == 'os' and not a.asname for a in n.names)]
    if len(imports) != 1 or python_binding_obscured(tree, 'os', imports[0], attributes=True):
        return ()
    roots = set()
    for name in ('_project_root', 'project_root'):
        bindings = [n for n in tree.body if isinstance(n, ast.ImportFrom) and n.module
                    and any(a.name == name and not a.asname for a in n.names)]
        if len(bindings) == 1 and not python_binding_obscured(tree, name, bindings[0]):
            roots.add(name)
    targets = set()
    for call in ast.walk(tree):
        if not isinstance(call, ast.Call) or call.keywords or not 2 <= len(call.args) <= 13:
            continue
        fn = call.func
        if not (isinstance(fn, ast.Attribute) and fn.attr == 'join'
                and isinstance(fn.value, ast.Attribute) and fn.value.attr == 'path'
                and isinstance(fn.value.value, ast.Name) and fn.value.value.id == 'os'):
            continue
        root, *parts = call.args
        if not (isinstance(root, ast.Call) and isinstance(root.func, ast.Name)
                and root.func.id in roots and not root.args and not root.keywords):
            continue
        values = [getattr(part, 'value', None) for part in parts]
        if not all(type(v) is str and re.fullmatch(r'[A-Za-z0-9_./ -]{1,160}', v)
                   and all(piece not in ('', '.', '..') for piece in v.split('/')) for v in values):
            continue
        path = '/'.join(values)
        if PurePosixPath(path).suffix.lower() in JS:
            targets.add(path)
    return tuple(sorted(targets))


# A bounded classic-script loader pattern. Do not infer arbitrary JS data flow
# or treat list membership without script creation/insertion as a load.
_LOADER_IDENT = r'[A-Za-z_$][A-Za-z0-9_$]*'
_LOADER_BASE = re.compile(
    rf"""const (?P<base>{_LOADER_IDENT}) = \(window\.GEMINI_APP_ROOT \|\| (?:''|"")\) \+ """
    r"""(?P<quote>['"])(?P<path>js/[A-Za-z0-9_/-]+)(?P=quote);""")
_LOADER_LIST = re.compile(rf'const (?P<name>{_LOADER_IDENT}) = \[')
_LOADER_ITEM = re.compile(
    rf'`\$\{{(?P<base>{_LOADER_IDENT})\}}/(?P<leaf>[A-Za-z0-9_/-]+\.js(?:\?v=[a-fA-F0-9]{{1,64}})?)`(?P<comma>,?)'
    r'(?:\s*//[^\n]*)?')
_LOADER_BODY = re.compile(
    rf'function (?P<fn>{_LOADER_IDENT})\(\) \{{\n'
    rf'const (?P<fragment>{_LOADER_IDENT}) = document\.createDocumentFragment\(\);\n'
    rf'(?P<list>{_LOADER_IDENT})\.forEach\((?P<item>{_LOADER_IDENT}) => \{{\n'
    rf"""const (?P<script>{_LOADER_IDENT}) = document\.createElement\((?:'script'|"script")\);\n"""
    r'(?P=script)\.src = (?P=item);\n'
    rf'(?:(?P=script)\.(?:defer = true|onload = {_LOADER_IDENT});\n){{0,2}}'
    r'(?P=fragment)\.appendChild\((?P=script)\);\n\}\);\n'
    r'document\.head\.appendChild\((?P=fragment)\);\n\}(?=\n|$)')


def written_script_list(path, text):
    """Recognize the ordered literal base/list/fragment loader, candidate only."""
    if 'window.GEMINI_APP_ROOT' not in text or 'document.createDocumentFragment' not in text:
        return ()
    text = re.sub(r'/\*.*?\*/', '', text, flags=re.S)
    lines = [line.strip() for line in text.splitlines() if line.strip()
             and not line.lstrip().startswith('//')]
    code = '\n'.join(lines)
    bases = [(index, m) for index, line in enumerate(lines) if (m := _LOADER_BASE.fullmatch(line))]
    if len(bases) != 1:
        return ()
    index, base = bases[0]
    if (base['path'] != posixpath.dirname(path)
            or not re.search(r'(?m)^' + re.escape(lines[index]) + r'\r?$', text)):
        return ()
    listing = _LOADER_LIST.fullmatch(lines[index+1]) if index+1 < len(lines) else None
    if listing is None:
        return ()
    values = []
    for end in range(index+2, min(len(lines), index+132)):
        if lines[end] == '];':
            break
        entry = _LOADER_ITEM.fullmatch(lines[end])
        if not entry or entry['base'] != base['base'] or (values and not values[-1][1]):
            return ()
        values.append((entry['leaf'], entry['comma']))
    else:
        return ()
    if not values or len({value for value, _ in values}) != len(values):
        return ()
    body = _LOADER_BODY.match('\n'.join(lines[end+1:]))
    if not body or body['list'] != listing['name']:
        return ()
    names = (base['base'], listing['name'], body['fn'], body['fragment'], body['item'], body['script'])
    if len(set(names)) != len(names):
        return ()
    # Extra mentions can hide mutation, aliasing or competing binding. Stay unknown.
    def count(name):
        return len(re.findall(r'(?<![\w$])' + re.escape(name) + r'(?![\w$])', code))
    if (count(base['base']) != len(values)+1 or count(listing['name']) != 2
            or count(body['fn']) != 2 or body['fn']+'();' not in lines[end+1:]
            or not re.search(r'(?m)^' + re.escape(body['fn']) + r'\(\);\r?$', text)):
        return ()
    return tuple(base['path']+'/'+value for value, _ in values)

def written_worker_scripts(text):
    if 'importScripts(' not in text:
        return ()
    lines = declaration_lines(text.splitlines())
    lines = lines[1:] if lines[:1] in (("'use strict';",), ('"use strict";',)) else lines
    lines = lines[1:] if lines[:1] == ("if (typeof importScripts === 'function') {",) else lines
    targets = []
    for line in lines:
        if not (match := re.fullmatch(r'''importScripts\((['"])([A-Za-z0-9_][A-Za-z0-9_/-]*\.js)\1\);''', line)):
            break
        targets.append('./' + match[2])
    return tuple(targets)

def written_css_assets(path, text, paths):
    # Keep the exact, separately pinned asset reader generation intact. Its
    # generic matcher consumes '@import url(' as a token instead of the URL.
    # Normalize only the advisory input; the original source is never rewritten.
    text = re.sub(r'/\*.*?\*/', '', text, flags=re.S)
    text = re.sub(r'@import\s+(?=url\()', '', text, flags=re.I)
    links, _ = extract(path, text, paths)
    return sorted(target for target, kind in links if kind == 'css-asset' and target.endswith('.css'))


class PageScriptSources(ScriptSources):
    """Resolve ordinary relative src paths without relaxing manifest authority."""

    def __init__(self, page, text):
        self.page = page
        self.styles, self.style_base = [], False
        super().__init__(text.splitlines())
        if self.style_base:
            self.styles = []

    def handle_starttag(self, tag, attrs):
        if not self.inert:
            values = dict(attrs)
            if tag == 'base' and 'href' in values:
                self.style_base = True
            if (tag == 'link' and len(values) == len(attrs)
                    and 'stylesheet' in (values.get('rel') or '').lower().split() and values.get('href')):
                self.styles.append(values['href'])
        if self.page != ENTRY_PAGE and tag == 'script' and len(attrs) == 1 and attrs[0][0] == 'src':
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
        self.page_styles, self.css_sources = {}, {}
        self.manifest = {}
        self.script_lists = {}
        self.python_script_paths = {}
        self.owners = defaultdict(set)
        self.namespace_owners = defaultdict(set)
        self.readers = defaultdict(set)
        self.test_assets = defaultdict(set)
        self.factory_writes = defaultdict(list)
        self.factory_calls = {}
        self.factory_test_reads = defaultdict(set)
        self.browser_exports = BrowserExportInputs()

    def observe(self, _cell, entry, profile, text, _roles, *, runtime=True):
        path = entry.path
        suffix = PurePosixPath(path).suffix.lower()
        if suffix in JS and profile['category'] == 'test-candidate':
            for asset in written_test_assets(path, text):
                if asset != path:
                    self.test_assets[asset].add(path)
        if runtime and suffix in JS and 'window.' in text:
            self.browser_exports.observe(path, profile['category'], text)
        if runtime and suffix in JS and 'window.Eve' in text:
            calls = set(FACTORY_CALL.findall(text))
            if profile['category'] == 'source-candidate':
                self.factory_calls[path] = calls
                for member in FACTORY_DEF.findall(text):
                    self.factory_writes[member].append(path)
            elif profile['category'] == 'test-candidate':
                for member in calls:
                    self.factory_test_reads[member].add(path)
        if runtime and suffix in JS and profile['category'] == 'source-candidate' and len(owners := set(FACADE_INIT.findall(text))) == 1:
            owner = next(iter(owners)); escaped = re.escape(owner)
            if not re.search(r'\b(?:const|let|var|function|class)\s+' + escaped + r'(?![\w$])', text):
                for method in re.finditer(FACADE_METHOD.format(owner=escaped), text):
                    self.factory_writes['facade:' + owner + '.' + method[2]].append(path)
                    self.factory_calls.setdefault(path,set()).update('facade:' + owner + '.' + name for name in
                        re.findall(FACADE_CALL.format(indent=re.escape(method[1])), method[3]))
        if not runtime:
            return
        if suffix == '.py' and profile['category'] in ('source-candidate', 'script-candidate'):
            if targets := written_python_script_paths(text):
                self.python_script_paths[path] = targets
        if suffix == '.html':
            page = PageScriptSources(path, text)
            self.pages[path], self.page_styles[path] = page.sources, page.styles
        if suffix == '.css':
            self.css_sources[path] = text
        if (path.startswith(CHUNK_LOADER.removesuffix('.js') + '.') or path in (CHUNK_LOADER, ASSET_OWNER)
                or path.startswith(posixpath.dirname(CHUNK_LOADER) + '/')
                and 'window.EveModuleManifestParts.styles =' in text):
            self.manifest[path] = text.splitlines()
        if suffix in JS and profile['category'] == 'source-candidate':
            targets = [(value, SCRIPT_LIST_EDGE) for value in written_script_list(path, text)]
            targets += [(value, WORKER_SCRIPT_EDGE) for value in written_worker_scripts(text)]
            if targets:
                self.script_lists[path] = targets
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

        for owner, row in known.items():
            if row['kind'] == 'stylesheet-catalog':
                for target in row['assets']:
                    yield owner, target, STYLE_MANIFEST_EDGE
        for owner, values in self.page_styles.items():
            for value in values:
                targets, _ = resolve_asset(owner, value, nodes)
                if len(targets) == 1 and targets[0].endswith('.css'):
                    yield owner, targets[0], HTML_STYLE_EDGE
        for owner, text in self.css_sources.items():
            for target in written_css_assets(owner, text, nodes):
                yield owner, target, CSS_ASSET_EDGE

        for owner, values in self.script_lists.items():
            for value, kind in values:
                targets, _ = resolve_asset(owner, value, nodes)
                if len(targets) == 1:
                    yield owner, targets[0], kind

        for owner, values in self.python_script_paths.items():
            for value in values:
                if value in nodes and value != owner:
                    yield owner, value, PYTHON_SCRIPT_PATH_EDGE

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
            for reader in self.factory_calls.keys() & order.keys():
                for member in self.factory_calls[reader]:
                    owners = self.factory_writes.get(member, ())
                    if (member.startswith('facade:') and len(owners) == 1 and owners[0] in requested_namespace_owners
                            and owners[0] in order and owners[0] != reader and order[owners[0]] <= order[reader]):
                        yield reader, owners[0], FACADE_EDGE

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

    def factory_tests(self, requested, declared):
        """One written factory-to-factory hop; no dependency or qualification edges."""
        registrations = defaultdict(set)
        for loader, target, kind in declared:
            if kind in DECLARATION_EDGES:
                registrations[target].add(loader)
        unique = {member: paths[0] for member, paths in self.factory_writes.items()
                  if len(paths) == 1 and paths[0] in registrations}
        consumers = defaultdict(set)
        for member, tests in self.factory_test_reads.items():
            if member in unique:
                consumers[unique[member]].update(tests)
        matches = defaultdict(lambda: defaultdict(set))
        for path, tests in consumers.items():
            for member in self.factory_calls.get(path, ()):
                subject = unique.get(member)
                if subject in requested and subject != path and registrations[subject] & registrations[path]:
                    for test in tests:
                        matches[subject][test].add(path)
        return {subject: {test: sorted(via) for test, via in tests.items()}
                for subject, tests in matches.items()}

    def project(self, graph, requested):
        nodes = {row['path']: row for row in graph['nodes']}
        declared = list(self.load_edges(nodes, requested))
        # Reaching a shared page or manifest through one registered script is
        # not equivalent to editing the whole page or manifest itself.
        boundaries = {nodes[source]['id'] for source, _, kind in declared
                      if source in nodes and source not in requested and kind in DECLARATION_EDGES}
        by_id = {row['id']: row for row in nodes.values()}
        edges = {(edge['source'], edge['target'], edge['kind']) for edge in graph['edges']
                 if not metadata_reference(edge, by_id) and edge['target'] not in boundaries}
        edges.update((nodes[source]['id'], nodes[target]['id'], kind)
                     for source, target, kind in declared
                     if source in nodes and target in nodes
                     and (kind in DECLARATION_EDGES or nodes[target]['id'] not in boundaries))
        documented = defaultdict(set)
        for edge in graph['edges']:
            source, target = by_id[edge['source']], by_id[edge['target']]
            if (edge['kind'] == 'documentation-reference-candidate'
                    and source['category'] == 'documentation' and target['category'] == 'test-candidate'):
                documented[target['path']].add(source['path'])
        return dict(graph, testAssetCandidates=self.asset_tests(requested & nodes.keys()),
                    documentedTestReferences={p: sorted(docs) for p, docs in documented.items()},
                    browserFactoryTestCandidates=self.factory_tests(requested, declared),
                    browserExportTestCandidates=self.browser_exports.tests(
                        requested, {target for _, target, kind in declared if kind in DECLARATION_EDGES}),
                    edges=[dict(source=source, target=target, kind=kind)
                           for source, target, kind in sorted(edges)])
