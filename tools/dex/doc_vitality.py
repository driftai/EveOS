"""Documentation Vitality: how much of a document still points at things that exist.

A Markdown file is measured by the references it makes that can be checked against the snapshot:
repository paths in backticks or links, `npm run <script>` names and `dex.py <subcommand>` names.
The share that still resolve is its freshness estimate; a stale reference is a lead (the doc drifted
or the thing it names was removed), never proof the document is wrong. A document with fewer than
MIN_REFS checkable references is left to the reference prior, like any other asset.
"""
import json
import posixpath
import re
import subprocess

MIN_REFS = 3
TICK = re.compile(r'`([^`\n]{3,200})`')
LINK = re.compile(r'\]\(([^)\s#]+)(?:#[^)]*)?\)')
NPM = re.compile(r'npm\s+run\s+(?:--silent\s+|-s\s+)?([A-Za-z][A-Za-z0-9:_.\-]*)')
DEX = re.compile(r'dex\.py\s+([a-z][a-z-]+)')
PATHISH = re.compile(r'^(?:\./)?[A-Za-z0-9_.\-]+(?:/[A-Za-z0-9_.\-\[\]*{}$]+)+/?$')
SKIP = ('http:', 'https:', 'mailto:', 'data:', 'file:', 'C:', 'c:', '~', '/')


def references(doc, text):
    """(kind, value) pairs this document makes that the snapshot can confirm or refute."""
    found = set()
    for value in TICK.findall(text) + LINK.findall(text):
        value = value.strip().split()[0] if value.strip() else ''
        if not value or value.startswith(SKIP) or any(c in value for c in '*{}$<>|[]') or not PATHISH.match(value):
            continue
        found.add(('path', value))
    found |= {('npm', name) for name in NPM.findall(text)}
    found |= {('dex', name) for name in DEX.findall(text)}
    return found


def bases(doc):
    """The document's folder and every folder above it, nearest first: subprojects write paths from their own root."""
    out, d = [], posixpath.dirname(doc)
    while True:
        out.append(d)
        if not d:
            return out
        d = posixpath.dirname(d)


def join(base, value):
    return posixpath.normpath(posixpath.join(base, value)).rstrip('/') if base else posixpath.normpath(value).rstrip('/')


def resolve_relative(doc, value):
    """Resolve a ./ or ../ relative path against the document's folder; None if it escapes repo root."""
    norm = posixpath.normpath(posixpath.join(posixpath.dirname(doc), value)).rstrip('/')
    if not norm or norm == '.' or norm == '..' or norm.startswith('../'):
        return None
    return norm


def checkable(doc, kind, value, ctx):
    """Only references that clearly point into this repository count: a model id or a runtime path does not."""
    paths, dirs, scripts, commands = ctx
    if kind != 'path':
        return True
    if value.startswith('../'):
        rel = resolve_relative(doc, value)
        if not rel:
            return False
        head = rel.split('/')[0]
        return head in paths or head in dirs
    value = value[2:] if value.startswith('./') else value
    head = value.split('/')[0]
    return head not in ('.', '..') and any(join(b, head) in paths or join(b, head) in dirs for b in bases(doc))


def resolves(doc, kind, value, ctx):
    paths, dirs, scripts, commands = ctx
    if kind == 'npm':
        return any(value in names for names in scripts.values())  # Docs often `cd` into a subproject first.
    if kind == 'dex':
        return value in commands
    if value.startswith('../'):
        rel = resolve_relative(doc, value)
        return bool(rel and (rel in paths or rel in dirs))
    value = value[2:] if value.startswith('./') else value
    return any(join(b, value) in paths or join(b, value) in dirs for b in bases(doc))


def context(paths, text):
    """Lookup sets shared by every document in one snapshot."""
    dirs = {posixpath.dirname(p) for p in paths}
    for d in list(dirs):
        while d:
            d = posixpath.dirname(d)
            dirs.add(d)
    scripts = {}
    for p, t in text.items():
        if posixpath.basename(p) == 'package.json':
            try:
                scripts[posixpath.dirname(p)] = set(json.loads(t).get('scripts', {}))
            except ValueError:
                pass
    commands = set(re.findall(r"['\"]([a-z]+(?:-[a-z]+)*)['\"]", '\n'.join(
        t for p, t in text.items() if p.startswith('tools/dex/') and p.endswith('.py'))))
    return set(paths), dirs, scripts, commands


def measure(doc, text, ctx):
    refs = {(k, v) for k, v in references(doc, text) if checkable(doc, k, v, ctx)}
    if len(refs) < MIN_REFS:
        return None
    stale = sorted(f'{k}:{v}' for k, v in refs if not resolves(doc, k, v, ctx))
    return dict(refs=len(refs), stale=stale, percent=round(100 * (len(refs) - len(stale)) / len(refs), 1))


def measure_all(repo, docs, text, paths, retired=()):
    """Every document's reading; references Git ignores (runtime output, local state) are not checkable.

    A path retired with owner approval still resolves: writing down what was retired is history, not drift.
    """
    ctx = context(list(paths) + list(retired), text)
    refs = {doc: {(k, v) for k, v in references(doc, text.get(doc, '')) if checkable(doc, k, v, ctx)} for doc in docs}
    def candidates(doc, v):
        if v.startswith('../'):
            rel = resolve_relative(doc, v)
            return [rel] if rel else []
        v = v[2:] if v.startswith('./') else v
        return [join(b, v) for b in bases(doc)[:1] + ['']]
    wanted = sorted({candidate + tail for doc in docs for k, v in refs[doc]
                     if k == 'path' and not resolves(doc, k, v, ctx)
                     for candidate in candidates(doc, v) for tail in ('', '/')})
    ignored = set()
    if wanted:
        # Git's -z protocol is byte-exact on Windows too: text-mode stdin turns LF
        # into CRLF and check-ignore quotes the resulting literal carriage returns.
        payload = b'\0'.join(p.encode('utf-8') for p in wanted) + b'\0'
        result = subprocess.run(['git', '-C', str(repo), 'check-ignore', '--no-index', '-z', '--stdin'],
                                input=payload, capture_output=True)
        if result.returncode not in (0, 1):
            raise ValueError('Could not determine ignored documentation references')
        ignored = {p.decode('utf-8') for p in result.stdout.split(b'\0') if p}
    results = {}
    for doc in docs:
        keep = {(k, v) for k, v in refs[doc] if k != 'path' or resolves(doc, k, v, ctx) or not any(
            candidate + tail in ignored for candidate in candidates(doc, v) for tail in ('', '/'))}
        if len(keep) >= MIN_REFS:
            stale = sorted(f'{k}:{v}' for k, v in keep if not resolves(doc, k, v, ctx))
            results[doc] = dict(refs=len(keep), stale=stale, percent=round(100 * (len(keep) - len(stale)) / len(keep), 1))
    return results
