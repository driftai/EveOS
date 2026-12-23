"""Bounded advisory test references, not execution or qualification evidence."""
from collections import defaultdict
from pathlib import PurePosixPath
import posixpath
import re

from relationships import JS

TEST_EXPORT_EDGE = 'test-browser-export-reference-candidate'
GLOBAL_WRITE = re.compile(r'\bwindow\.([A-Za-z_$][\w$]*)[ \t]*=(?!=|>)')
GLOBAL_ALIAS = re.compile(r'(?m)^[ \t]*window\.([A-Za-z_$][\w$]*)[ \t]*=[ \t]*\1[ \t]*;[ \t]*\r?$')
LOCAL_FUNCTION = re.compile(r'(?m)^[ \t]*(?:async[ \t]+)?function[ \t]+([A-Za-z_$][\w$]*)[ \t]*\(')
# Exact written function references in a test object property, not execution proof.
TEST_EXPORT_READ = re.compile(r'(?m)^[ \t]*[A-Za-z_$][\w$]*:[ \t]*window\.([A-Za-z_$][\w$]*)[ \t]*,?[ \t]*\r?$')


class BrowserExportInputs:
    def __init__(self):
        self.global_writes = defaultdict(list)
        self.alias_exports = defaultdict(set)
        self.export_test_reads = defaultdict(set)

    def observe(self, path, category, text):
        if category == 'source-candidate':
            for member in GLOBAL_WRITE.findall(text):
                self.global_writes[member].append(path)
            for member in set(GLOBAL_ALIAS.findall(text)) & set(LOCAL_FUNCTION.findall(text)):
                self.alias_exports[member].add(path)
        elif category == 'test-candidate':
            for member in set(TEST_EXPORT_READ.findall(text)) - set(GLOBAL_WRITE.findall(text)):
                self.export_test_reads[member].add(path)

    def tests(self, requested, registered):
        """Direct unique registered named-function aliases, advisory references only."""
        matches = defaultdict(set)
        for member, tests in self.export_test_reads.items():
            writes = self.global_writes.get(member, ())
            if len(writes) == 1:
                path, = writes
                if path in requested and path in registered and path in self.alias_exports.get(member, ()):
                    matches[path].update(tests)
        return {path: sorted(tests) for path, tests in matches.items()}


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
