"""Conservative relationship candidates from tracked text, never executable imports."""
from pathlib import PurePosixPath
import ast
import posixpath
import re

JS = {'.js', '.mjs', '.cjs', '.ts', '.tsx', '.jsx'}
SUFFIXES = ('', '.js', '.mjs', '.cjs', '.ts', '.tsx', '.jsx', '.json', '.py',
            '/index.js', '/index.ts', '/__init__.py')
# Literal references are candidates, not proofs of execution. No source snippets exported.
LITERAL = re.compile(r'''["']((?:\.{1,2}/|/|[\w.-]+/)[\w./@+ -]{1,300})["']''')
JS_MODULE = re.compile(r'''\b(?:from\s*|import\s*\(?\s*|require\s*\(\s*)["']([^"'\n]{1,300})["']''')
JS_CALL = re.compile(r'\b(?:import|require)\s*\(')
JS_LITERAL_ARGUMENT = re.compile(r'''\s*["'][^"'\n]{1,300}["']\s*(?:,|\))''')
JS_EXPORT = re.compile(r'(?m)^\s*export\s+(?:default\s+)?(?:async\s+)?(?:function|class|const|let|var)\s+([A-Za-z_$][\w$]*)')
MD_LINK = re.compile(r'\]\(([^\s)#]{1,300})(?:#[^)]*)?\)')
GENERIC = {'main','init','setup','run','start','stop','test','config','default','handler','index','render'}


def resolve(paths, source, value, *, relative=False):
    if ':' in value or '\\' in value or '\x00' in value:
        return []
    parent = posixpath.dirname(source)
    if value.startswith('/'):
        bases = [value.lstrip('/')]
    elif value.startswith('.') or relative:
        bases = [posixpath.join(parent, value)]
    else:
        bases = [posixpath.join(parent, value), value]
    result = set()
    for base in bases:
        normal = posixpath.normpath(base)
        if normal == '..' or normal.startswith('../'):
            continue
        for suffix in SUFFIXES:
            candidate = normal + suffix
            if candidate in paths and candidate != source:
                result.add(candidate)
    return sorted(result)


def inspect(path, text, paths, category):
    """Return resolved candidate edges, named capability hints and coverage flags."""
    suffix = PurePosixPath(path).suffix.lower()
    edges, names, flags = set(), set(), set()
    def add(value, kind, relative=False):
        found = resolve(paths, path, value, relative=relative)
        if len(found) > 1:
            flags.add('ambiguous-reference')
        if not found and value.startswith('.'):
            flags.add('unresolved-relative-reference')
        for dest in found:
            edges.add((dest, kind))
    if suffix == '.py':
        try:
            tree = ast.parse(text)
        except (SyntaxError, ValueError, RecursionError):
            flags.add('python-parse-unavailable')
        else:
            for node in tree.body:
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and not node.name.startswith('_'):
                    names.add(node.name)
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        add(alias.name.replace('.', '/'), 'python-import-candidate')
                elif isinstance(node, ast.ImportFrom):
                    module = (node.module or '').replace('.', '/')
                    prefix = ('./' + '../' * (node.level - 1)) if node.level else ''
                    if module:
                        add(prefix + module, 'python-import-candidate')
                    for alias in node.names:
                        if alias.name != '*':
                            add(prefix + (module+'/' if module else '') + alias.name, 'python-import-candidate')
                elif isinstance(node, ast.Call):
                    callee = node.func
                    if ((isinstance(callee, ast.Name) and callee.id in {'__import__', 'import_module'})
                            or (isinstance(callee, ast.Attribute) and callee.attr == 'import_module')):
                        flags.add('dynamic-module-reference-candidate')
            flags.add('python-static-only')
    elif suffix in JS or path.endswith('.js.part'):
        if any(not JS_LITERAL_ARGUMENT.match(text, match.end()) for match in JS_CALL.finditer(text)):
            flags.add('computed-module-reference-candidate')
        for match in JS_MODULE.finditer(text):
            call = JS_CALL.match(text, match.start())
            if call and not JS_LITERAL_ARGUMENT.match(text, call.end()):
                continue
            value = match[1]
            if value.startswith(('.', '/')):
                add(value, 'js-module-candidate')
        names.update(m[1] for m in JS_EXPORT.finditer(text))
        flags.add('javascript-lexical-only')
    else:
        flags.add('literal-only')
    kind = ('test-reference-candidate' if category == 'test-candidate' else
            'documentation-reference-candidate' if category == 'documentation' else 'literal-reference-candidate')
    for match in LITERAL.finditer(text):
        add(match[1], kind)
    if suffix == '.md':
        for match in MD_LINK.finditer(text):
            add(match[1], 'documentation-reference-candidate', relative=True)
    # Names are hints only; short/generic identifiers are deliberately excluded.
    keys = {re.sub(r'[^a-z0-9]', '', name.lower()) for name in names}
    keys = {key for key in keys if len(key) >= 6 and key not in GENERIC}
    return sorted(edges), sorted(keys), sorted(flags)
