"""Advisory test-runner lane evidence: is a test-like cell run by some registered lane?

COVERED: named, globbed or discovered by a package script, workflow, hook or a runner file those reach.
MANUAL_ONLY: only documentation names it or a documented glob/discovery matches it.
NO_RUNNER: no recognized lane and no tracked file names it. UNKNOWN: anything else.
Text and glob matching only; nothing is executed. A general reference from a covered
file is not evidence of a runner. Not run is not proof of absent value.
"""
from collections import defaultdict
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
        if packages and rule.match(PurePosixPath(path).name):
            found.add(path)
    return found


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
    frontier = dict(runners)
    for _ in range(2):
        following = {}
        for runner, base in frontier.items():
            text = snap.text.get(runner, '')
            here = posixpath.dirname(runner)
            for literal in LITERAL.findall(text):
                for root in {here, base, ''}:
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
    for runner in runners:
        text = snap.text.get(runner, '')
        quoted = set(LITERAL.findall(text))
        for path in tests:
            parts = PurePosixPath(path).parts
            if len(parts) > 2 and '/'.join(parts[-3:-1]) + '/' in text and parts[-1].split('.')[0] in quoted:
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
    return covered, runners, documented_lanes(snap, tracked), written


def documented_lanes(snap, tracked):
    """Globs and unittest discovery written in documentation: a manual lane, not a registered one."""
    manual = defaultdict(set)
    for doc, text in snap.text.items():
        if not doc.endswith(('.md', '.txt', '.rst')):
            continue
        base = posixpath.dirname(doc)
        for word in re.findall(r'''[\w./-]*/[\w./-]*\*[\w.*-]*''', text):
            rule = glob_regex(posixpath.normpath(posixpath.join(base, word)))
            manual.update({path: manual[path] | {'documented-glob:' + doc} for path in tracked if rule.match(path)})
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
            state, reason = 'COVERED', 'named, globbed or discovered by a registered lane'
        elif ref['documentationFiles'] or path in manual:
            state, reason = 'MANUAL_ONLY', 'documented but not named by any recognized lane'
            lanes = sorted(manual.get(path, ()))
        elif path in written:
            state, reason = 'UNKNOWN', 'written discovery candidate; runner and working directory not established'
        elif ref['referencingFiles'] == 0 and not any(path.startswith(d + '/') for d in dynamic):
            state, reason = 'NO_RUNNER', 'no recognized lane and no tracked reference by name'
        else:
            state, reason = 'UNKNOWN', 'referenced or near a dynamic runner, but no recognized lane'
        rows[path] = dict(state=state, reason=reason, lanes=lanes[:LIMIT], laneCount=len(lanes))
        if path in written:
            rows[path]['writtenDiscoveryCandidates'] = sorted(written[path])[:LIMIT]
    return rows

