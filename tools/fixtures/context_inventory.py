"""Tracked engineering asset discovery. Inventory is not behavior qualification."""
import re
from pathlib import PurePosixPath

# Explicit engineering surfaces; never enumerate runtime data, local files or ZIPs.
def classify(name):
    parts=PurePosixPath(name).parts
    if not parts or any(p in ('.','..') for p in parts): return None
    if not re.fullmatch(r'[A-Za-z0-9_./ -]+',name) or any(p.lower() in ('node_modules','vendor','runtime','data','secrets','private','__pycache__') for p in parts): return None
    if name.startswith('tools/fixtures/') and name.endswith(('.py','.js','.cjs','.mjs','.json','.md')): return 'fixtures'
    if name.startswith('tools/smoke/') and name.endswith(('.py','.js','.cjs','.mjs','.ps1')): return 'smokes'
    if name.startswith('tools/qualification/') and name.endswith(('.py','.js','.cjs','.mjs','.ps1','.json','.md')): return 'qualification'
    if (name.startswith('tests/') or ('tests' in parts and name.startswith('tools/'))) and name.endswith(('.py','.js','.cjs','.mjs','.ts')): return 'tests'
    if name in ('AGENTS.md','README.md') or ((name.startswith('docs/') or name.startswith('tools/')) and name.endswith('.md')): return 'docs'
    return None


def inventory_from_tree(raw, commit):
    if not re.fullmatch(r'[0-9a-f]{40}',commit) or len(raw)>4*1024*1024: raise ValueError('CONTEXT_TREE_BOUND')
    assets={k:[] for k in ('docs','tests','smokes','qualification','fixtures')}
    seen=set()
    for entry in raw.split(b'\0'):
        if not entry: continue
        header, sep, path=entry.partition(b'\t')
        if not sep: raise ValueError('CONTEXT_TREE_FORMAT')
        mode, kind, oid=header.decode('ascii').split(' ')
        if mode not in ('100644','100755') or kind!='blob': continue
        name=path.decode('utf-8','strict');category=classify(name)
        if not category: continue
        if name in seen or not re.fullmatch(r'[0-9a-f]{40}',oid): raise ValueError('CONTEXT_TREE_IDENTITY')
        seen.add(name)
        if len(seen)>8192: raise ValueError('CONTEXT_ASSET_BOUND')
        assets[category].append({'path':name,'gitBlob':oid})
    for rows in assets.values(): rows.sort(key=lambda x:x['path'])
    return {'schema':1,'status':'PASS','commit':commit,'counts':{k:len(v) for k,v in assets.items()},'assets':assets,
            'meaning':'Tracked engineering asset presence only; no execution, source excerpts, historical verdict reconciliation or deployment claims.'}
