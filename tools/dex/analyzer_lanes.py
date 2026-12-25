"""Advisory test-runner lane evidence: is a test-like cell run by some registered lane?

COVERED: written route candidate from a package script, workflow, hook or runner; not actual execution.
MANUAL_ONLY: only documentation names it or a documented glob/discovery matches it.
NO_RUNNER: no recognized lane and no tracked file names it. UNKNOWN: anything else.
Text and glob matching only; nothing is executed. A general reference from a covered
file is not evidence of a runner. Not run is not proof of absent value.
"""
from collections import defaultdict
import ast
from pathlib import PurePosixPath
import json
import posixpath
import re

LANE_SUFFIXES = ('.js', '.cjs', '.mjs', '.py', '.json', '.ps1', '.sh', '.bat', '.yml', '.yaml')
LITERAL = re.compile(r'''['"`]([^'"`\s]{1,200})['"`]''')
DISCOVER = re.compile(r'''discover['"]?\s*,?\s*['"]?\s*(?:-t['"]?\s*,?\s*['"]?[\w./-]+['"]?\s*,?\s*['"]?\s*)?'''
                      r'''-s['"]?\s*,?\s*['"]?([\w./-]+)['"]?(?:\s*,?\s*['"]?-p['"]?\s*,?\s*['"]?([\w.*?\[\]-]+))?''')
# Recognize packages that opt into an unfiltered pytest directory invocation.
# Do not infer coverage for selections, ignores, or custom collection options.
PYTEST_DIR = re.compile(
    r"(?:python(?:3(?:\.\d+)?)?(?: -B)? -m )?pytest"
    r"(?: (?:-q|-v|-p no:cacheprovider))* ['\"]?([\w./-]+)/?['\"]?\Z")
DYNAMIC_RUNNER = re.compile(r'readdir|globSync|glob\(|os\.listdir|\.iterdir\(|\.glob\(')
PLAYWRIGHT_DIR = re.compile(r'''testDir\s*:\s*['"]([^'"]+)['"]''')
LIMIT = 8
NATIVE_DISCOVERY_SOURCES = tuple('tools/qualification/' + name + '.py' for name in (
    'eveos_named_unittest', 'eveos_timed_qualification_execution', 'eveos_affected_selection'))


def glob_regex(pattern):
    parts = (re.escape(c) if c not in '*?' else ('[^/]*' if c == '*' else '[^/]') for c in pattern)
    return re.compile(''.join(parts).replace('[^/]*[^/]*', '.*') + r'\Z')


def package_scripts(snap):
    """Yield (working directory, script name, command) from every tracked manifest and hook."""
    for path, text in snap.text.items():
        if PurePosixPath(path).name == 'package.json' and 'node_modules/' not in path:
            try:
                scripts = json.loads(text).get('scripts') or {}
            except (ValueError, AttributeError):
                continue
            for name, command in scripts.items() if isinstance(scripts, dict) else ():
                if isinstance(command, str):
                    yield posixpath.dirname(path), path + '#' + name, command
        elif path.startswith(('.github/workflows/', 'tools/hooks/')):
            yield '', path, text


def resolve(base, literal, tracked):
    literal = literal.strip('\'"`').split('?')[0]
    if not literal or literal.startswith(('-', 'http')):
        return None
    candidate = posixpath.normpath(posixpath.join(base, literal)) if base else posixpath.normpath(literal)
    return candidate if candidate in tracked else None


def discover_targets(base, directory, pattern, snap):
    root = posixpath.normpath(posixpath.join(base, directory)) if base else posixpath.normpath(directory)
    rule = glob_regex(pattern or 'test*.py')
    found = set()
    for path in snap.by_path:
        parent = posixpath.dirname(path)
        if not path.endswith('.py') or not (parent == root or parent.startswith(root + '/')):
            continue
        chain = PurePosixPath(posixpath.relpath(parent, root)).parts if parent != root else ()
        packages = all(posixpath.join(root, *chain[:i + 1], '__init__.py') in snap.by_path for i in range(len(chain)))
        name = PurePosixPath(path).name
        if packages and re.fullmatch(r'[_a-z]\w*\.py', name, re.I) and rule.match(name):
            found.add(path)
    return found


def native_unittest_discovery(snap):
    """Resolve the existing named qualification route from committed syntax, not code execution.

    Only the literal default-top-level unittest grammar is supported. A changed or
    dynamic command chain remains unknown; this never establishes an affected trigger.
    """
    try:
        runner, execution, selector = (ast.parse(snap.text[path]) for path in NATIVE_DISCOVERY_SOURCES)
    except (KeyError, SyntaxError, ValueError, RecursionError):
        return {}
    def binding(tree, name):
        matches = [n.value for n in tree.body if isinstance(n, ast.Assign)
                   and any(isinstance(t, ast.Name) and t.id == name for t in n.targets)]
        stores = sum(isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store) and n.id == name
                     for n in ast.walk(tree))
        return matches[0] if len(matches) == stores == 1 else None
    def expression(tree, name, expected):
        node = binding(tree, name)
        return node is not None and ast.unparse(node) == ast.unparse(ast.parse(expected, mode='eval').body)
    def imports(tree, module, name):
        return any(isinstance(n, ast.ImportFrom) and n.module == module
                   and any(a.name == name and a.asname is None for a in n.names)
                   for n in ast.walk(tree))
    if not (expression(runner, 'LOGICAL_ARGV',
                       "('python', '-B', '-m', 'tools.qualification.eveos_named_unittest', *DISCOVERY)")
            and expression(execution, 'DEX_DISCOVERY_ARGS', 'LOGICAL_ARGV[1:]')
            and expression(execution, 'ROOT', 'Path(__file__).resolve().parents[2]')
            and imports(execution, 'eveos_named_unittest', 'LOGICAL_ARGV')
            and imports(selector, 'eveos_timed_qualification_execution', 'DEX_DISCOVERY_ARGS')):
        return {}
    # Require actual calls through the existing owners, not strings or notes.
    def calls(tree, owner, function):
        bodies = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == owner]
        if len(bodies) != 1:
            return ()
        return (n for n in ast.walk(bodies[0]) if isinstance(n, ast.Call) and ast.unparse(n.func) == function)
    if not (any(len(n.args) >= 2 and ast.unparse(n.args[0]) == "'dex-contracts'"
                and ast.unparse(n.args[1]) == '[sys.executable, *DEX_DISCOVERY_ARGS]'
                for n in calls(selector, 'build_affected_plan', 'gate'))
            and any(n.args and ast.unparse(n.args[0]) == 'argv'
                    and any(k.arg == 'cwd' and ast.unparse(k.value) == 'ROOT' for k in n.keywords)
                    for n in calls(execution, 'run_gate', 'subprocess.Popen'))
            and any(not n.args and all(k.arg not in ('argv', None) for k in n.keywords)
                    and any(k.arg == 'module' and ast.unparse(k.value) == 'None' for k in n.keywords)
                    for n in calls(runner, 'main', 'unittest.main'))):
        return {}
    try:
        argv = ast.literal_eval(binding(runner, 'DISCOVERY'))
    except (TypeError, ValueError, SyntaxError, RecursionError):
        return {}
    if not (isinstance(argv, tuple) and all(isinstance(a, str) for a in argv)
            and argv[:2] == ('discover', '-s') and argv[-1:] == ('-q',)
            and (len(argv) == 4 or len(argv) == 6 and argv[3] == '-p')):
        return {}
    directory, pattern = argv[2], argv[4] if len(argv) == 6 else 'test*.py'
    if not (re.fullmatch(r'[\w./-]+', directory) and not directory.startswith(('.', '/'))
            and '..' not in PurePosixPath(directory).parts and re.fullmatch(r'[\w.*?-]+', pattern)):
        return {}
    # The selector triggers the gate for every source under the discovered directory
    # (DEX_ROOT plus a dex_path() predicate used by build_affected_plan): then edits to any
    # discovered test also run it, so the route is a lane rather than a candidate.
    triggered = (expression(selector, 'DEX_ROOT', repr(directory.rstrip('/') + '/'))
                 and any(isinstance(n, ast.FunctionDef) and n.name == 'dex_path' and 'DEX_ROOT' in ast.unparse(n)
                         for n in selector.body)
                 and any(ast.unparse(n.func) == 'dex_path' for body in selector.body
                         if isinstance(body, ast.FunctionDef) and body.name == 'build_affected_plan'
                         for n in ast.walk(body) if isinstance(n, ast.Call)))
    kind = 'native-discover-triggered' if triggered else 'native-discover'
    route = f'{kind}:dex-contracts:{directory}:{pattern}'
    return {p: route for p in discover_targets('', directory, pattern, snap)}


def lane_coverage(snap):
    """Map tracked files to the lane evidence that names or globs them."""
    tracked = set(snap.by_path)
    named = defaultdict(list)
    for path in tracked:
        named[PurePosixPath(path).name].append(path)
    covered = defaultdict(set)
    runners = {}
    for base, owner, command in package_scripts(snap):
        for part in re.split(r'&&|\|\||;|\|', command):
            words = part.split()
            for index, word in enumerate(words):
                word = word.strip('\'"`')
                if '*' in word and '/' in word:
                    rule = glob_regex(posixpath.normpath(posixpath.join(base, word)) if base else word)
                    for path in tracked:
                        if rule.match(path):
                            covered[path].add('glob:' + owner)
                    continue
                target = resolve(base, word, tracked)
                if target is None and re.fullmatch(r'\w+(?:\.\w+)+', word):  # python -m a.b / unittest a.b
                    target = resolve(base, word.replace('.', '/') + '.py', tracked)
                if target:
                    covered[target].add('script:' + owner)
                    if target.endswith(LANE_SUFFIXES):
                        runners.setdefault(target, base)
            pytest_dir = PYTEST_DIR.fullmatch(part.strip())
            if pytest_dir:
                root = posixpath.normpath(posixpath.join(base, pytest_dir.group(1)))
                if root not in {'.', '..'} and not root.startswith(('../', '/')):
                    # Direct children only: keep this heuristic conservative.
                    for path in tracked:
                        name = PurePosixPath(path)
                        if (posixpath.dirname(path) == root and name.suffix == '.py'
                                and (name.name.startswith('test_') or name.name.endswith('_test.py'))):
                            covered[path].add('pytest-directory:' + owner)
            for directory, pattern in DISCOVER.findall(part):
                for path in discover_targets(base, directory, pattern, snap):
                    covered[path].add('unittest-discover:' + owner)
    # Explicit file lists in runner files, bounded to two hops from a registered lane.
    frontier, quoted_cache = dict(runners), {}
    for _ in range(2):
        following = {}
        for runner, base in frontier.items():
            text = snap.text.get(runner, '')
            here = posixpath.dirname(runner)
            literals = quoted_cache.get(runner)
            if literals is None:
                literals = quoted_cache[runner] = set(LITERAL.findall(text))
            roots = tuple(dict.fromkeys((here, base, '')))
            for literal in literals:
                for root in roots:
                    target = resolve(root, literal, tracked)
                    if target and target != runner:
                        covered[target].add('runner-list:' + runner)
                        if target.endswith(LANE_SUFFIXES) and target not in runners:
                            following[target] = base
                        break
                else:
                    if '/' not in literal and '.' in literal:
                        for path in named.get(literal, ()):
                            if path.startswith(here + '/'):
                                covered[path].add('runner-list:' + runner)
        runners.update(following)
        frontier = following
    # Explicit name lists built from a directory template, e.g. `tests/reliability/${n}.test.cjs`.
    tests = [p for p in tracked if snap.classes[p][1] == 'test-candidate' and p not in covered]
    test_templates = [(p, '/'.join(parts[-3:-1]) + '/', parts[-1].split('.')[0])
                      for p in tests if len(parts := p.split('/')) > 2]
    for runner in runners:
        text = snap.text.get(runner, '')
        quoted = quoted_cache.get(runner)
        if quoted is None:
            quoted = set(LITERAL.findall(text))
        for path, folder, stem in test_templates:
            if stem in quoted and folder in text:
                covered[path].add('runner-template:' + runner)
    # Code can record a command without running it, or run it with a different
    # working directory (Piano and World Portal do). Do not turn such strings
    # into registered root-relative execution. Keep qualified paths as hints.
    written = defaultdict(set)
    for path, text in snap.text.items():
        if (path.endswith(('.py', '.js', '.cjs', '.mjs')) and 'discover' in text
                and snap.classes[path][1] in ('source-candidate', 'script-candidate')):
            for directory, pattern in DISCOVER.findall(text):
                if '/' not in directory or directory.startswith(('.', '/')):
                    continue
                for target in discover_targets('', directory, pattern, snap):
                    written[target].add('written-discover:' + path)
    for path, text in snap.text.items():
        if PurePosixPath(path).name.startswith('playwright.config.'):
            for directory in PLAYWRIGHT_DIR.findall(text):
                root = posixpath.normpath(posixpath.join(posixpath.dirname(path), directory))
                for target in tracked:
                    if target.startswith(root + '/') and re.search(r'\.(spec|test)\.[cm]?[jt]s$', target):
                        covered[target].add('playwright-testDir:' + path)
    for path, route in native_unittest_discovery(snap).items():
        (covered if route.startswith('native-discover-triggered:') else written)[path].add(route)
    return covered, runners, documented_lanes(snap, tracked), written


def documented_lanes(snap, tracked):
    """Globs and unittest discovery written in documentation: a manual lane, not a registered one."""
    manual, cache = defaultdict(set), {}
    for doc, text in snap.text.items():
        if not doc.endswith(('.md', '.txt', '.rst')):
            continue
        base = posixpath.dirname(doc)
        for word in set(re.findall(r'''[\w./-]*/[\w./-]*\*[\w.*-]*''', text)):
            norm = posixpath.normpath(posixpath.join(base, word))
            matched = cache.get(norm)
            if matched is None:
                rule = glob_regex(norm)
                prefix = norm.split('*')[0].split('?')[0]
                pool = (p for p in tracked if p.startswith(prefix)) if prefix else tracked
                matched = cache[norm] = tuple(p for p in pool if rule.match(p))
            for path in matched:
                manual[path].add('documented-glob:' + doc)
        for directory, pattern in DISCOVER.findall(text):
            for path in discover_targets(base, directory, pattern, snap):
                manual[path].add('documented-discover:' + doc)
    return manual


def test_runner(snap, refs, coverage):
    covered, runners, manual, written = coverage
    dynamic = {posixpath.dirname(path) for path in runners if DYNAMIC_RUNNER.search(snap.text.get(path, ''))}
    rows = {}
    for path in snap.by_path:
        if snap.classes[path][1] != 'test-candidate':
            continue
        lanes = sorted(covered.get(path, ()))
        ref = refs[path]
        if lanes:
            state, reason = 'COVERED', 'named, globbed or discovered by a written test route; execution not established'
        elif ref['documentationFiles'] or path in manual:
            state, reason = 'MANUAL_ONLY', 'documented but not named by any recognized lane'
            lanes = sorted(manual.get(path, ()))
        elif path in written:
            state, reason = 'UNKNOWN', ('native discovery candidate; affected trigger and execution not established'
                                        if any(x.startswith('native-discover:') for x in written[path])
                                        else 'written discovery candidate; runner and working directory not established')
        elif ref['referencingFiles'] == 0 and not any(path.startswith(d + '/') for d in dynamic):
            state, reason = 'NO_RUNNER', 'no recognized lane and no tracked reference by name'
        else:
            state, reason = 'UNKNOWN', 'referenced or near a dynamic runner, but no recognized lane'
        rows[path] = dict(state=state, reason=reason, lanes=lanes[:LIMIT], laneCount=len(lanes))
        if path in written:
            rows[path]['writtenDiscoveryCandidates'] = sorted(written[path])[:LIMIT]
    return rows

