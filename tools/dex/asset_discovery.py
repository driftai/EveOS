"""Bounded static asset discovery. Evidence is candidate, not execution proof."""
import json
import posixpath
import re
from html.parser import HTMLParser
from pathlib import PurePosixPath

EXT = r'(?:js\.part|mjs|cjs|js|tsx|ts|jsx|css|html|json|svg|png|jpe?g|webp|ico|woff2?|wasm|py|part)'
ASSET = re.compile(r'^[\w./@+% -]{1,300}\.'+EXT+r'$', re.I)
QUOTED = re.compile(r'''(["'`])([^"'`\r\n]{1,400})\1''')
CSS = re.compile(r'''(?:url\(\s*|@import\s+)(?:["']?)([^"'\s);]{1,400})''', re.I)
ROOT_PREFIXES = ('js/', 'css/', 'server/', 'tools/', 'config/', 'extension/')
TEXT_EXT = {'.html','.css','.js','.mjs','.cjs','.ts','.tsx','.jsx','.json','.part'}


def clean(value):
    value=value.strip()
    if not value or value.startswith(('//','#')) or ':' in value or '\\' in value or '${' in value:
        return None
    value=re.split(r'[?#]',value,maxsplit=1)[0]
    return value if ASSET.fullmatch(value) else None


def resolve_asset(source, value, paths):
    value=clean(value)
    if value is None:return (),False
    parent=posixpath.dirname(source)
    if value.startswith('/'):
        # Origin root is often a tool's public directory, not repository root.
        options=[value.lstrip('/')]
        if '/public/' in source:options.append(source.split('/public/',1)[0]+'/public/'+value.lstrip('/'))
    elif value.startswith(('./','../')):
        options=[posixpath.join(parent,value)]
    else:
        options=[posixpath.join(parent,value)]
        if value.startswith(ROOT_PREFIXES):options.append(value)
        if source.startswith('tools/World-Book/app/'):
            options.append('tools/World-Book/app/'+value)
    found=tuple(sorted({p for x in options if (p:=posixpath.normpath(x)) in paths and p!=source}))
    return found,True


class Tags(HTMLParser):
    def __init__(self):super().__init__(convert_charrefs=True);self.refs=[]
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        keys={'script':('src',),'link':('href',),'iframe':('src',),'img':('src',),'source':('src',),'object':('data',),'embed':('src',),'video':('src','poster'),'audio':('src',)}.get(tag,())
        for key in keys:
            if a.get(key):self.refs.append((a[key],'html-asset'))
    handle_startendtag=handle_starttag


def json_strings(value):
    stack=[value]
    while stack:
        x=stack.pop()
        if isinstance(x,str):yield x
        elif isinstance(x,dict):stack.extend(x.values())
        elif isinstance(x,list):stack.extend(x)


def extract(path,text,paths):
    suffix=PurePosixPath(path).suffix.lower()
    refs=set();flags=set();links=set()
    if suffix not in TEXT_EXT:return links,flags
    if suffix=='.html':
        parser=Tags();parser.feed(text);parser.close();refs.update(parser.refs)
    if suffix=='.css':refs.update((m[1],'css-asset') for m in CSS.finditer(text))
    if suffix=='.json':
        try:value=json.loads(text)
        except (ValueError,RecursionError):flags.add('json-parse-unavailable')
        else:
            # A package script is not evidence of runtime membership. Keep it separate.
            if PurePosixPath(path).name=='package.json' and isinstance(value,dict):
                value={k:v for k,v in value.items() if k in ('main','module','browser','exports','bin')}
            refs.update((v,'json-asset') for v in json_strings(value))
    elif suffix in {'.js','.mjs','.cjs','.ts','.tsx','.jsx','.part','.html'}:
        refs.update((m[2],'quoted-asset') for m in QUOTED.finditer(text))
    for value,kind in refs:
        found,eligible=resolve_asset(path,value,paths)
        if len(found)>1:flags.add('ambiguous-asset-reference');continue
        if found:links.add((found[0],kind))
        elif eligible:flags.add('unresolved-asset-candidate')
    return links,flags
