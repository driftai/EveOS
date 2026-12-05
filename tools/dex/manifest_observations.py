"""Discover literal EveOS asset declarations from their actual boot registration."""

from html.parser import HTMLParser
import re

from snapshot import blob_prefixes

POLICY = 'tools/dex/manifest_observations.py'
ENTRY_PAGE = 'EveOS.html'
CHUNK_LOADER = 'js/config/manifest/scripts.js'
ASSET_OWNER = 'js/config/manifest.js'
PARTS_INIT = 'window.EveModuleManifestParts = window.EveModuleManifestParts || {};'
CHUNKS_INIT = 'window.EveModuleManifestScriptChunks = window.EveModuleManifestScriptChunks || [];'
CHUNK_START = PARTS_INIT + '\n' + CHUNKS_INIT + '\nwindow.EveModuleManifestScriptChunks.push('
STYLES_START = PARTS_INIT + '\nwindow.EveModuleManifestParts.styles = '
CHUNK_ASSEMBLY = (PARTS_INIT,CHUNKS_INIT,
    'window.EveModuleManifestParts.scripts = window.EveModuleManifestScriptChunks.reduce((allScripts, chunk) => {',
    'if (Array.isArray(chunk)) {','allScripts.push(...chunk);','}','return allScripts;','}, []);')
ASSET_ASSEMBLY = (PARTS_INIT,'window.EveModuleManifest = {',
    'scripts: Array.isArray(window.EveModuleManifestParts.scripts) ? [...window.EveModuleManifestParts.scripts] : [],',
    'styles: Array.isArray(window.EveModuleManifestParts.styles) ? [...window.EveModuleManifestParts.styles] : []','};')
REGULAR = ('100644','100755')
LITERAL = re.compile(r"""\s*(["'])([A-Za-z0-9_./ -]+\.(?:js|mjs|css)(?:\?v=[0-9a-f]{12})?)\1\s*(,|$)""")


class ScriptSources(HTMLParser):
    def __init__(self, lines):
        super().__init__()
        self.sources = []
        self.template_depth = 0
        self.feed('\n'.join(lines))
        self.close()

    def handle_starttag(self, tag, attrs):
        if tag=='template':
            self.template_depth+=1
        if tag=='script' and not self.template_depth:
            valid = len(attrs)==1 and attrs[0][0]=='src'
            self.sources.extend((value.split('?',1)[0],valid) for key,value in attrs if key=='src' and value)

    def handle_endtag(self, tag):
        if tag=='template' and self.template_depth:
            self.template_depth-=1


def declaration_lines(lines):
    lines = [line.strip() for line in lines or () if line.strip() and not line.lstrip().startswith('//')]
    if lines and re.fullmatch(r'/\*[^*]*\*/',lines[0]):
        lines.pop(0)
    return tuple(lines)


def literal_assets(text, exact, extensions):
    if not text.startswith('[') or not text.endswith(']'):
        return ()
    assets,offset = [],0
    body = text[1:-1].strip()
    while offset<len(body):
        match = LITERAL.match(body,offset)
        if not match:
            return ()
        target = match[2].split('?',1)[0]
        if not target.endswith(extensions) or exact.get(target,{}).get('mode') not in REGULAR:
            return ()
        assets.append(target)
        offset = match.end()
    if len(assets)>512 or len(set(assets))!=len(assets):
        return ()
    return tuple(assets)


def declarations(exact, documents):
    if not documents.get(ENTRY_PAGE):
        return {}
    scripts = ScriptSources(documents[ENTRY_PAGE]).sources
    counts = {}
    for index,(path,valid) in enumerate(scripts):
        counts.setdefault(path,[]).append(index if valid else None)
    owners = ((ASSET_OWNER,ASSET_ASSEMBLY),(CHUNK_LOADER,CHUNK_ASSEMBLY))
    indexes = {path:row[0] for path,grammar in owners if len(row:=counts.get(path,[]))==1
               and row[0] is not None and declaration_lines(documents.get(path))==grammar}
    if ASSET_OWNER not in indexes:
        return {}
    observed = {}
    for path,lines in documents.items():
        if not lines or len(positions:=counts.get(path,[]))!=1 or positions[0] is None:
            continue
        if positions[0]>=indexes[ASSET_OWNER]:
            continue
        text = '\n'.join(declaration_lines(lines))
        if text.startswith(CHUNK_START) and text.endswith(');') and positions[0]<indexes.get(CHUNK_LOADER,-1)<indexes[ASSET_OWNER]:
            kind,owners = 'script-chunk',(CHUNK_LOADER,ASSET_OWNER)
            assets = literal_assets(text[len(CHUNK_START):-2],exact,('.js','.mjs'))
        elif text.startswith(STYLES_START) and text.endswith(';'):
            kind,owners = 'stylesheet-catalog',(ASSET_OWNER,)
            assets = literal_assets(text[len(STYLES_START):-1],exact,('.css',))
        else:
            continue
        if assets:
            observed[path] = dict(kind=kind,owners=owners,assets=assets)
    for path in [path for path,row in observed.items() if row['kind']=='stylesheet-catalog']:
        if sum(declaration_lines(lines)[:2]==declaration_lines(documents[path])[:2] for lines in documents.values())!=1:
            observed.pop(path,None)
    return observed


def inventory(repo, entries, exact):
    index = {entry.path:entry for entry in entries if entry.mode in REGULAR}
    entry = index.get(ENTRY_PAGE)
    if entry is None:
        return {}
    cap = 256 * 1024
    text = blob_prefixes(repo,[entry],limit=cap,prefix_lines=None)
    lines = text.get(entry.oid,(None,))[0]
    if lines is None:
        return {}
    declared = {path for path,_ in ScriptSources(lines).sources}
    inputs = [index[path] for path in sorted(declared & index.keys()) if path.endswith(('.js','.mjs'))]
    values = blob_prefixes(repo,inputs,limit=cap,prefix_lines=None)
    documents = {row.path:values.get(row.oid,(None,))[0] for row in inputs}
    documents[ENTRY_PAGE]=lines
    return declarations(exact,documents)
