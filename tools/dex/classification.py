"""Provisional taxonomy: inventory coverage is not semantic classification confidence."""
from pathlib import PurePosixPath
import re

CODE = {'.js', '.mjs', '.cjs', '.css', '.html', '.py', '.ps1', '.bat', '.sh', '.ts', '.tsx', '.jsx', '.cs', '.cpp', '.c', '.h', '.rs', '.go', '.java'}
DOC = {'.md', '.rst', '.txt', '.adoc'}
CONFIG = {'.json', '.yaml', '.yml', '.toml', '.ini', '.cfg', '.xml', '.lock', '.csv'}
EXCLUDED_PREFIXES = ('tools/Bookmark-Intel/', 'tools/Local-MoE-Harness/', 'tools/World-Book/tools/World-Portal/outer/orogen/', 'tools/WatchFusion/voxelvision/', 'tools/WatchFusion/nuvio/')
EXTERNAL_DIRS = {'vendor', 'third-party', 'third_party', 'node_modules'}


HELPER_DIRS = ('/helpers/', '/fixtures/', '/support/')
TEST_NAME = re.compile(r'(^test_|[._-](test|spec|smoke)[._-]|_test\.py$|[._-](test|spec|smoke)$)', re.I)


def test_helper_candidate(path):
    # Existing path heuristic: reusable fixture support versus test names.
    stem = path.rsplit('/', 1)[-1].rsplit('.', 1)[0]
    return any(d in '/' + path for d in HELPER_DIRS) and not TEST_NAME.search(stem)


def classify(entry):
    p = PurePosixPath(entry.path)
    parts = p.parts
    lower = tuple(x.lower() for x in parts)
    suffix = p.suffix.lower()
    subsystem = '/'.join(parts[:2]) if len(parts) > 2 and parts[0] in ('tools', 'server', 'js', 'config') else (parts[0] if len(parts) > 1 else 'root')
    if entry.mode == '160000':
        return subsystem, 'gitlink', 'external-only', 'gitlink; contents outside snapshot'
    if entry.mode == '120000':
        return subsystem, 'symlink', 'external-only', 'symlink; never follow'
    if any(d in EXTERNAL_DIRS for d in lower[:-1]) or entry.path.startswith(EXCLUDED_PREFIXES):
        return subsystem, 'excluded-scope', 'external-only', 'existing size-policy exclusion or vendor path; ownership unverified'
    if any(d in ('build', 'dist') for d in lower[:-1]) or p.name.endswith('.min.js'):
        return subsystem, 'generated-candidate', 'external-only', 'path heuristic; provenance unverified'
    if suffix in DOC:
        return subsystem, 'documentation', 'external-proposal', 'extension heuristic'
    if suffix in CONFIG or p.name in ('Makefile', 'Dockerfile', '.gitignore', '.gitattributes'):
        return subsystem, 'configuration', 'external-proposal', 'extension/name heuristic'
    if suffix in CODE:
        test = (any(d in ('tests', 'test', 'smoke', 'fixtures') for d in lower[:-1])
                or 'smoke' in p.stem or p.stem.startswith('test_')
                or p.stem.endswith(('_test', '.test', '.spec'))
                or (suffix == '.py' and p.stem.endswith('_tests')))
        return subsystem, 'test-candidate' if test else 'source-candidate', 'inline-candidate', 'extension/path heuristic; runtime safety unverified'
    return subsystem, 'unclassified', 'external-proposal', 'manual or adapter classification needed'
