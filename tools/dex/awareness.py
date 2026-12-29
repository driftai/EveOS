"""Immutable snapshot graph. Complete identity inventory; incomplete semantic evidence."""
from collections import Counter, defaultdict
from pathlib import Path
import argparse
import ast
import hashlib
import json
import os
import subprocess
import sys
from ledger import validate
from snapshot import snapshot
from ledger_genesis import canonical, profiles_from_draft
from relationships import GENERIC, LITERAL, connected_browser_roles, inspect, literal_browser_roles, resolve
import re

SCHEMA = 'eveos.dex.awareness.v1'
# Graph construction and its identity/classification inputs, not consumers of a built graph.
GRAPH_ANALYZERS = ('awareness.py','relationships.py','snapshot.py','classification.py','taxonomy.py',
                   'ledger_genesis.py','ledger.py','identity.py')


def analyzer_identity():
    folder=Path(__file__).resolve().parent
    return hashlib.sha256(canonical({n:hashlib.sha256((folder/n).read_bytes()).hexdigest()
                                   for n in GRAPH_ANALYZERS})).hexdigest()
ALLOWED = {'source-candidate','test-candidate','documentation','configuration',
           'source-fragment','script-candidate','git-hook','legal-document'}
LIMIT = 512 * 1024
BUDGET = 128 * 1024 * 1024
# Read only curated text categories; never inspect secret-looking extensions or names.
DENIED = {'.key','.pem','.pfx','.p12','.crt','.cer','.env','.jks','.keystore'}


def read_reason(entry, profile):
    name = Path(entry.path).name.lower()
    if Path(name).suffix in DENIED or any(s in name for s in ('credential','secret','password','token','.env')):
        return 'sensitive-name-metadata-only'
    if entry.mode not in ('100644','100755') or entry.kind != 'blob': return 'nonregular-metadata-only'
    if profile['category'] not in ALLOWED: return 'category-metadata-only'
    if entry.size is None or entry.size > LIMIT: return 'size-budget-metadata-only'
    return None


def review_entry(row, entries, nodes):
    """Bind display reads to both the exact tree and the graph's original scan boundary."""
    entry = entries.get(row['path'])
    node = nodes.get(row['id'])
    if (not entry or not node or entry.path!=node['path'] or entry.mode!=node['mode']
            or entry.oid!=row['revision'] or entry.oid!=node['oid'] or row['category']!=node['category']):
        raise ValueError('Review site differs from the exact source revision')
    if read_reason(entry,row) or node.get('coverage')!='candidate-analysis':
        raise ValueError('Review site is outside the eligible source population')
    return entry


def _extract_py_raw(text):
    """Pure AST + literal extraction matching relationships.inspect for .py blobs."""
    literals = [m[1] for m in LITERAL.finditer(text)]
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError):
        return [False, [], [], False, literals]
    raw_names = {n.name for n in tree.body
                 if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and not n.name.startswith('_')}
    keys = sorted({k for name in raw_names if len(k := re.sub(r'[^a-z0-9]', '', name.lower())) >= 6 and k not in GENERIC})
    imports, dyn = [], False
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.append(alias.name.replace('.', '/'))
        elif isinstance(node, ast.ImportFrom):
            module = (node.module or '').replace('.', '/')
            prefix = ('./' + '../' * (node.level - 1)) if node.level else ''
            if module:
                imports.append(prefix + module)
            for alias in node.names:
                if alias.name != '*':
                    imports.append(prefix + (module + '/' if module else '') + alias.name)
        elif isinstance(node, ast.Call):
            callee = node.func
            if ((isinstance(callee, ast.Name) and callee.id in {'__import__', 'import_module'})
                    or (isinstance(callee, ast.Attribute) and callee.attr == 'import_module')):
                dyn = True
    return [True, keys, sorted(set(imports)), dyn, literals]


def _inspect_py_from_raw(path, raw, paths, category):
    ok, keys, imports, dyn, literals = raw
    edges, flags = set(), set()
    def add(value, kind):
        found = resolve(paths, path, value, relative=False)
        if len(found) > 1: flags.add('ambiguous-reference')
        if not found and value.startswith('.'): flags.add('unresolved-relative-reference')
        for dest in found: edges.add((dest, kind))
    if not ok:
        flags.add('python-parse-unavailable')
    else:
        for value in imports: add(value, 'python-import-candidate')
        if dyn: flags.add('dynamic-module-reference-candidate')
        flags.add('python-static-only')
    lit_kind = ('test-reference-candidate' if category == 'test-candidate' else
                'documentation-reference-candidate' if category == 'documentation' else 'literal-reference-candidate')
    for value in literals: add(value, lit_kind)
    return sorted(edges), keys, sorted(flags)


def build_graph(root, ref, draft, profiles, *, observe=None):
    commit, tree, entries = snapshot(root,ref)
    validate(draft)
    if (draft['commit'],draft['tree']) != (commit,tree): raise ValueError('Ledger snapshot mismatch')
    if profiles is None: profiles = profiles_from_draft(commit,tree,entries,draft)
    by_id = {r['id']:r for r in draft['records']}
    records={r['path']:r for r in draft['records'] if r['state']=='active'}
    bypath={p['path']:p for p in profiles}
    paths={e.path for e in entries}
    if len(bypath)!=len(profiles) or set(records)!=paths or set(bypath)!=paths: raise ValueError('Coverage mismatch')
    nodes, edges, keys, duplicate = [], set(), defaultdict(set), defaultdict(list)
    browser_roles = defaultdict(lambda: {'read':set(), 'write':set()})
    total=0
    env={k:v for k,v in os.environ.items() if not k.upper().startswith('GIT_')}
    env.update(GIT_OPTIONAL_LOCKS='0',GIT_NO_REPLACE_OBJECTS='1')
    raw_blobs = []
    with subprocess.Popen(['git','-C',str(root),'cat-file','--batch'],env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE) as proc:
        try:
            for e in entries:
                r,p=records[e.path],bypath[e.path]
                if (r['oid'],r['mode'],r['id'])!=(e.oid,e.mode,p['id']): raise ValueError('Identity/object mismatch')
                reason=read_reason(e,p)
                if reason is None and total+e.size>BUDGET: reason='aggregate-budget-metadata-only'
                text=None
                if reason is None:
                    proc.stdin.write(e.oid.encode('ascii')+b'\n');proc.stdin.flush()
                    header=proc.stdout.readline().decode('ascii').split()
                    if header!=[e.oid,'blob',str(e.size)]: raise ValueError('Git blob mismatch')
                    data=proc.stdout.read(e.size)
                    if len(data)!=e.size or proc.stdout.read(1)!=b'\n': raise ValueError('Truncated blob')
                    total+=e.size
                    try: text=data.decode('utf-8-sig') if b'\0' not in data else None
                    except UnicodeDecodeError: text=None
                    if text is None: reason='nontext-metadata-only'
                raw_blobs.append((e,r,p,reason,text))
            proc.stdin.close()
            if proc.wait()!=0: raise ValueError('Git object reader failed')
        except BaseException:
            proc.kill();raise
    from dex_blob_cache import cached_browser_roles, cached_py_inspect_raw
    py_items = [(e.oid, text) for e, _, _, reason, text in raw_blobs if reason is None and e.path.lower().endswith('.py')]
    py_raw = cached_py_inspect_raw(root, py_items, _extract_py_raw)
    role_items = [(e.oid, e.path, text) for e, _, p, reason, text in raw_blobs
                  if reason is None and p['category'] in ('source-candidate', 'test-candidate')]
    role_map = cached_browser_roles(root, role_items, literal_browser_roles)
    for e, r, p, reason, text in raw_blobs:
        flags = []
        if reason is None:
            if e.path.lower().endswith('.py'):
                links, names, flags = _inspect_py_from_raw(e.path, py_raw[e.oid], paths, p['category'])
            else:
                links, names, flags = inspect(e.path, text, paths, p['category'])
            roles = set()
            if p['category'] in ('source-candidate', 'test-candidate'):
                roles, role_flags = role_map[f'{e.oid}:{e.path}']
                if p['category'] == 'test-candidate':
                    roles = {role for role in roles if role[:2] == ('global-function', 'read')}
                    role_flags = {'global-function-lexical-candidate'} if roles else set()
                flags = sorted(set(flags) | role_flags)
                for family, action, name in roles:
                    key = hashlib.sha256(name.encode()).hexdigest()
                    browser_roles[family, key][action].add(r['id'])
            for target, kind in links: edges.add((r['id'], records[target]['id'], kind))
            if p['category'] == 'source-candidate':
                for name in names: keys[hashlib.sha256(name.encode()).hexdigest()].add(r['id'])
                if e.size: duplicate[e.oid].append(r['id'])
            if observe is not None:
                observe(r['id'], e, p, text, roles)
            reason = 'candidate-analysis'
        nodes.append(dict(id=r['id'],path=e.path,oid=e.oid,mode=e.mode,category=p['category'],
                          subsystem=p['subsystem'],coverage=reason,flags=flags))
        if r.get('parents'):
            nodes[-1]['declaredParentLineage'] = [dict(id=parent,recordSha256=hashlib.sha256(canonical(by_id[parent])).hexdigest())
                                                    for parent in sorted(r['parents'])]
    role_edges, omitted_roles = connected_browser_roles(browser_roles)
    edges.update(role_edges)
    for node in nodes:
        if node['id'] in omitted_roles:
            node['flags'] = sorted(set(node['flags']) | {'browser-role-unresolved-or-budget'})
    groups=[dict(kind='name-overlap-candidate',key=k,ids=sorted(v)) for k,v in sorted(keys.items())]
    groups.extend(dict(kind='exact-blob-candidate',key=k,ids=sorted(v)) for k,v in sorted(duplicate.items()))
    return dict(schema=SCHEMA,commit=commit,tree=tree,analyzerIdentity=analyzer_identity(),nodes=nodes,
                edges=[dict(source=a,target=b,kind=c) for a,b,c in sorted(edges)],groups=groups,
                bytesRead=total,semanticCompleteness='UNPROVEN',qualification='NOT_QUALIFIED')


def summarize(graph):
    return dict(status='DEX03_AWARENESS_PASS',commit=graph['commit'],tree=graph['tree'],
                inventoryCount=len(graph['nodes']),categories=dict(Counter(n['category'] for n in graph['nodes'])),coverage=dict(Counter(n['coverage'] for n in graph['nodes'])),
                coverageFlags=dict(Counter(flag for n in graph['nodes'] for flag in n['flags'])),
                relationshipCandidates=len(graph['edges']),relationshipTypes=dict(Counter(e['kind'] for e in graph['edges'])),
                overlapGroups=dict(Counter(g['kind'] for g in graph['groups'] if len(g['ids'])>1)),
                bytesRead=graph['bytesRead'],semanticCompleteness='UNPROVEN',qualification='NOT_QUALIFIED',healthScore=None)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for key in ('repo','ledger','out'): p.add_argument('--'+key,type=Path,required=True)
    p.add_argument('--profiles',type=Path,help='Optional reviewed profiles. Otherwise derive provisional taxonomy from the draft ledger.')
    p.add_argument('--ref',default='HEAD');a=p.parse_args()
    profiles=[json.loads(x) for x in a.profiles.read_bytes().splitlines()] if a.profiles else None
    graph=build_graph(a.repo,a.ref,json.loads(a.ledger.read_bytes()),profiles)
    a.out.mkdir(parents=True,exist_ok=False)
    data=canonical(graph);(a.out/'graph.json').write_bytes(data)
    summary=summarize(graph);summary['graphSha256']=hashlib.sha256(data).hexdigest()
    (a.out/'summary.json').write_bytes(canonical(summary));print('DEX03_AWARENESS_PASS',json.dumps(summary))


if __name__=='__main__':
    try: main()
    except (ValueError,OSError,subprocess.CalledProcessError) as e: print('DEX03_ERROR',e,file=sys.stderr);sys.exit(1)
