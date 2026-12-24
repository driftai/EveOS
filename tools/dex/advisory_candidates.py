"""Bounded advisory candidate grouping, without assessment credit."""
from collections import Counter, defaultdict
import re
import ast
import math
from cell_review import canonical, sha
from relationships import GENERIC

GROUP_LIMIT=96
ORDER={'exact-blob':0,'exact-definition':1,'binding-name-independent-definition':2,
       'multiple-state-writers':3,'competing-global-owners':4,'shared-api-literal':5,'boolean-signal-contract':6,
       'guarded-owner-route':7,'same-symbol':8,'nested-callable-comparison':9}


def storage_write_groups(rows, source):
    groups=defaultdict(list)
    for cid,facts in source.items():
        row=rows[cid]
        for operation in facts.get('storageWrites',[]):
            family=operation['family']
            key=operation.get('keySha256')
            # A computed key cannot establish shared state across owners.
            # Scope it to the originating cell until the receiver and key are resolved.
            scope=key or cid
            disposition=('TEST_CANDIDATE' if row['category']=='test-candidate' else
                         'SESSION_STORAGE_CANDIDATE' if family=='sessionStorage' else 'WRITER_AUTHORITY_UNVERIFIED')
            groups[family,operation['operation'],scope,disposition].append(
                dict(cell=cid,line=operation['line'],column=operation['column'],dynamic=operation['dynamic']))
    return [
        dict(id=sha(canonical([family,operation,scope,disposition])),family=family,operation=operation,
             scope=scope,disposition=disposition,sites=sorted(sites,key=lambda row:(row['cell'],row['line'],row['column'])),
             cellCount=len({row['cell'] for row in sites}))
        for (family,operation,scope,disposition),sites in sorted(groups.items(),
            key=lambda pair:(-len(pair[1]),pair[0]))
    ]


def guarded_owner_routes(rows, source):
    owners=defaultdict(list)
    for cell,facts in source.items():
        if rows[cell]['category']=='test-candidate':
            continue
        for symbol in facts['symbols']:
            owners[symbol['name']].append((cell,symbol))
    for name,declared in sorted(owners.items()):
        if len(declared)!=1:
            continue
        predecessor,symbol=declared[0]
        if not (route:=symbol.get('ownerRoute')):
            continue
        target=route['target']
        if not symbol.get('topLevelMember') or target.rsplit('.',1)[-1]!=name.rsplit('.',1)[-1]:
            continue
        destinations=owners.get(target,())
        if len(destinations)!=1 or destinations[0][0]==predecessor:
            continue
        successor,definition=destinations[0]
        if not definition.get('topLevelMember') or definition.get('ownerRoute'):
            continue
        sites=dict(predecessor=predecessor,successor=successor,sourceDefinitionLine=symbol['line'],
                   successorDefinitionLine=definition['line'],**route)
        yield dict(id=sha(canonical(['guarded-owner-route',name,target,predecessor,successor])),
                   kind='guarded-owner-route',key=name,members=[predecessor,successor],
                   subsystems=sorted({rows[c]['subsystem'] for c in (predecessor,successor)}),
                   status='INVESTIGATE',ownerRoute=sites)


def candidates(rows, source, graph):
    groups=defaultdict(set)
    writers=defaultdict(set)
    shapes,signals=defaultdict(list),defaultdict(list)
    callables=defaultdict(list)
    omitted=Counter()
    for item in graph['groups']:
        if item['kind']=='exact-blob-candidate' and len(item['ids'])>1:
            groups['exact-blob',item['key']].update(item['ids'])
    for cid,facts in source.items():
        for symbol in facts['symbols']:
            name=symbol['name'].casefold()
            if len(name)>=5 and name not in GENERIC:
                groups['same-symbol',name].add(cid)
        for route in facts['apiLiterals']:
            groups['shared-api-literal',route].add(cid)
        for role in facts['roles']:
            if role['operation']=='write' and role['family'] in ('browser-storage','global-function'):
                kind='multiple-state-writers' if role['family']=='browser-storage' else 'competing-global-owners'
                writers[kind,role['key']].add(cid)
        if rows[cid]['category']!='test-candidate':
            for signal in facts.get('globalBooleanSignals',()):
                if len(sites:=signals[signal['key']])<=GROUP_LIMIT:
                    sites.append(dict(cell=cid,**{k:v for k,v in signal.items() if k!='key'}))
        for lead in facts.get('nestedCallableComparison',{}).get('sites',()):
            row=rows[cid]
            if (lead['path'],lead['revision'],lead['mode'])!=(row['path'],row.get('revision'),row.get('mode')):
                continue
            category='test' if row['category']=='test-candidate' else 'source'
            key=category+':'+lead['safeClass']+':'+lead['shapeFingerprint']
            # Bound occurrence count, not just distinct cell count.
            if len(sites:=callables[key])<=GROUP_LIMIT:
                sites.append(dict(cell=cid,**lead))
        for unit in facts['definitions']:
            # Test peers and production peers are separate eligible populations.
            category='test' if rows[cid]['category']=='test-candidate' else 'source'
            key=category+':'+unit['fingerprint']
            shapes['exact-definition',key].append((cid,unit))
            if 'bindingIndependentFingerprint' in unit:
                key=category+':'+unit['bindingIndependentFingerprint']
                shapes['binding-name-independent-definition',key].append((cid,unit))
    groups.update(writers)
    for key,units in shapes.items():
        members={cid for cid,_ in units}
        if len(members)<2:
            continue
        if key[0]=='binding-name-independent-definition' and len({u.get('symbol') for _,u in units})<2:
            continue
        groups[key]=members
    for key,sites in signals.items():
        if len(sites)>GROUP_LIMIT:
            omitted['boolean-signal-contract']+=1
            continue
        writers={row['cell'] for row in sites if row['role']=='write'}
        readers={row['cell'] for row in sites if row['role']=='compare'}
        if writers and readers and len(writers|readers)>1:
            groups['boolean-signal-contract',key]=writers|readers
    for key,sites in callables.items():
        if len(sites)>GROUP_LIMIT:
            omitted['nested-callable-comparison']+=1
            continue
        members={site['cell'] for site in sites}
        if len(members)>1 and any(site['coveredByMeasuredDefinition'] for site in sites):
            groups['nested-callable-comparison',key]=members
    result=[]
    for (kind,key),cells in groups.items():
        if len(cells)<2:
            continue
        if len(cells)>GROUP_LIMIT:
            omitted[kind]+=1
            continue
        domains=sorted({rows[cid]['subsystem'] for cid in cells})
        members=sorted(cells,key=lambda cid:rows[cid]['path'])
        group=dict(id=sha(canonical([kind,key,members])),kind=kind,key=key,members=members,
                   subsystems=domains,status='INVESTIGATE')
        if kind=='boolean-signal-contract':
            group['signalSites']=sorted(signals[key],key=lambda row:(row['cell'],row['line'],row['column']))
        if kind=='nested-callable-comparison':
            group.update(callableSites=sorted(callables[key],key=lambda site:(site['path'],site['startOffset'],site['endOffset'])),
                disposition='SYNTAX_CANDIDATE_ONLY',semanticEquivalenceEstablished=False,
                extractionSafetyEstablished=False,measurementCredit=False)
        if (kind,key) in shapes:
            group['definitions']=[dict(cell=cid,line=unit['startLine'],endLine=unit['endLine'],
                                      symbol=unit.get('symbol'))
                                  for cid,unit in sorted(shapes[kind,key],key=lambda item:(item[0],item[1]['ordinal']))]
        result.append(group)
    result.extend(guarded_owner_routes(rows,source))
    result.sort(key=lambda group:(ORDER[group['kind']],-len(group['subsystems']),len(group['members']),group['key']))
    peers=Counter()
    for (kind,_),units in shapes.items():
        if kind=='exact-definition' and len({cid for cid,_ in units})>1:
            peers.update(cid for cid,_ in units)
    return result,dict(omitted),peers



# Candidate grouping is a shared hint, not a measured clause outcome.
CANDIDATE_GROUP_CLAUSES = {
    'exact-definition':'dup-code', 'binding-name-independent-definition':'dup-code',
    'nested-callable-comparison':'dup-code',
    'multiple-state-writers':'fragmentation', 'competing-global-owners':'fragmentation',
    'shared-api-literal':'contract-divergence', 'boolean-signal-contract':'contract-divergence',
}


# Operation peers are bounded suggestions, independent of measured scorecard clauses.
def operation_key(site):
    return (site['operation'], site.get('family'), tuple(site.get('bounds', ())), site.get('signature'))


def python_operations(parsed):
    """Reuse python_shape's tree. Restrict slot leads to simple assignments in this function."""
    tree, count, _, _ = parsed
    if not tree or count > 100000:
        return dict(state='UNAVAILABLE')
    sites, omitted = [], 0

    def bound(node):
        if (isinstance(node,ast.Call) and isinstance(node.func,ast.Name) and
                node.func.id in ('min','max') and not node.keywords and len(node.args)==2):
            for index, arg in enumerate(node.args):
                if (isinstance(arg,ast.Constant) and type(arg.value) in (float,int) and
                        -2**53 < arg.value < 2**53 and math.isfinite(arg.value)):
                    return node.func.id,arg.value,node.args[1-index]
        return None,None,None

    def visit(node, parent, params, leads):
        nonlocal omitted
        if isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef)):
            params = [p.arg for p in node.args.posonlyargs + node.args.args]
            leads = {}
        elif isinstance(node,(ast.ClassDef,ast.Lambda,ast.ListComp,ast.DictComp,ast.SetComp,ast.GeneratorExp)):
            params, leads = [], {}
        if isinstance(node,ast.Assign) and len(node.targets)==1 and isinstance(node.targets[0],ast.Name):
            val = node.value
            if (isinstance(val,ast.Call) and isinstance(val.func,ast.Name) and val.func.id in ('float','int')
                    and len(val.args)==1 and not val.keywords):
                val = val.args[0]
            if isinstance(val,ast.Name) and val.id in params:
                leads.setdefault(node.targets[0].id,set()).add(params.index(val.id))
        outer, x, child = bound(node)
        if outer:
            inner, y, value = bound(child)
            if inner and outer!=inner and not isinstance(value,(ast.Constant,ast.Starred)):
                lo, hi = (x,y) if outer=='max' else (y,x)
                if lo < hi:
                    name = value.id if isinstance(value,ast.Name) else ''
                    slots = set(leads.get(name, ()))
                    if name in params:
                        slots.add(params.index(name))
                    effect = ('return' if isinstance(parent,ast.Return) else
                              'binding' if isinstance(parent,ast.Assign) else 'nested')
                    if len(sites)<128:
                        sites.append(dict(operation='numeric-clamp',bounds=[lo,hi],line=node.lineno,
                                          column=node.col_offset,parameterSlots=sorted(slots),operand=name,
                                          effect=effect,input=[]))
                    else:
                        omitted += 1
        for child in ast.iter_child_nodes(node):
            visit(child,node,params,leads)

    try:
        visit(tree,None,[],{})
    except RecursionError:
        return dict(state='UNAVAILABLE')
    return dict(state='PARSED',sites=sites,omitted=omitted)


def entry_contexts(view, cid, limit):
    labels = sorted(view.contexts[key]['label'] for key in view.memberships[cid]
                    if view.contexts[key]['kind'] in ('entry-candidate','declared-context'))
    return dict(entryContexts=labels[:limit],entryContextCount=len(labels))


def dependency_edges(view, origin):
    edges = defaultdict(set)
    for direction, adjacent, endpoint in [('outgoing',view.outgoing,'target'),('incoming',view.incoming,'source')]:
        for edge in adjacent[origin]:
            if edge['kind'] in view.dependency_kinds:
                edges[edge[endpoint]].add((direction,edge['kind']))
    return edges


def operation_peers(view, origin, limit, *, unlinked=False):
    """Match named parameter flow, fixed intervals and codec/storage direction."""
    edges = dependency_edges(view, origin)
    row = view.rows[origin]
    anchors = defaultdict(list)
    for site in row['advisory'].get('operations', ()):
        anchors[operation_key(site)].append(site)
    peers = []
    for cid, other in view.rows.items():
        if cid == origin or (row['category']=='test-candidate') != (other['category']=='test-candidate'):
            continue
        if unlinked and cid in edges:
            continue
        matches, shared = {}, set()
        for site in other['advisory'].get('operations', ()):
            key = operation_key(site)
            if key not in anchors:
                continue
            anchor = next((a for a in anchors[key] if a.get('keySha256') == site.get('keySha256')), anchors[key][0])
            same_key = bool(site.get('keySha256') and anchor.get('keySha256') == site['keySha256'])
            if same_key:
                shared.add((site['family'],site['keySha256']))
            if key not in matches or same_key and not matches[key]['sameLiteralKey']:
                matches[key] = dict(operation=site['operation'],origin=anchor,peer=site,sameLiteralKey=same_key)
        if matches:
            ordered = sorted(matches.values(),key=lambda m:(not m['sameLiteralKey'],m['peer']['line']))
            peers.append(dict(**view.locate(cid),overlap=ordered[:limit],matchCount=len(matches),
                              sharedKeys=len(shared),**entry_contexts(view,cid,limit),
                              directEdges=[dict(direction=d,kind=k) for d,k in sorted(edges.get(cid,()))]))
    peers.sort(key=lambda p:(-p['sharedKeys'],-p['matchCount'],p['path']))
    return peers[:limit], len(peers)


def annotated_routes(report, text):
    """Filter guarded routes to the actual preceding, target-specific JS comment."""
    symbols = report.get('symbols', [])
    if not report.get('deprecationLines'):
        return symbols
    lines = re.split(r'\r\n|[\r\n\u2028\u2029]', text)
    for symbol in symbols:
        route = symbol.get('ownerRoute')
        if not route:
            continue
        for line in reversed(report['deprecationLines']):
            if not 0 < symbol['line'] - line <= 16:
                continue
            marker = r'\s*(?:/\*+|//|\*)?\s*@deprecated\s+Use\s+' + re.escape(route['target']) + r'(?:\s+instead)?\.?\s*(?:\*/)?\s*'
            between = lines[line:symbol['line']-1]
            if (re.fullmatch(marker,lines[line-1]) and
                    all(not part.strip() or part.lstrip().startswith('*') for part in between)):
                route['annotationLine'] = line
                break
    return symbols


def annotated_data_moves(report, text):
    """Recognize a parsed inline move comment on a narrow empty member declaration."""
    if not report.get('deprecationLines'):
        return []
    member = r'[A-Za-z_$][\w$]*\.[A-Za-z_$][\w$]*'
    marker = re.compile(r'\s*('+member+r')\s*=\s*(?:\[\s*\]|\{\s*\})\s*;\s*//\s*'
                        r'Deprecated:\s+Moved to ('+member+r')\s*\.?\s*', re.I)
    lines = re.split(r'\r\n|[\r\n\u2028\u2029]', text)
    rows = []
    for line in sorted(set(report.get('deprecationLines', ()))):
        if 0 < line <= len(lines) and (match := marker.fullmatch(lines[line-1])):
            old, target = match.groups()
            if old != target:
                rows.append(dict(predecessor=old,target=target,annotationLine=line,
                                 basis='PARSED_MOVE_ANNOTATION_WRITTEN_EMPTY_COLLECTION'))
    return rows


def delegation_review(view, origin, name, limit):
    """Explicit references only. A namespace can escape the scanned graph."""
    owner = name.split('.')[0]
    exported = owner in view.rows[origin]['advisory'].get('published', ())
    consumers, tests, dynamic = [], [], []
    for cid, row in view.rows.items():
        for symbol, kind, line, column in row['advisory'].get('uses', ()):
            if symbol not in (name, owner+'.*'):
                continue
            bucket = (tests if row['category']=='test-candidate' else
                      dynamic if kind=='dynamic' else consumers)
            bucket.append(dict(**view.locate(cid),kind=kind,line=line,column=column))
    assessment = ('ACTIVE_DELEGATION_CANDIDATE' if consumers else
                  'COMPATIBILITY_REVIEW' if exported or dynamic or tests else 'NO_DIRECT_USE_FOUND')
    return dict(assessment=assessment, exposure='exported-namespace' if exported else 'unresolved',
                consumerCount=len(consumers), consumers=consumers[:limit], testUseCount=len(tests),
                testUses=tests[:limit], dynamicUseCount=len(dynamic), dynamicUses=dynamic[:limit],
                consumerClosureEstablished=False)


def writer_context(view, members):
    encodings = set()
    guarded = set()
    propagation = False
    for cid, sites in members.items():
        for site in sites:
            if site.get('flagEncoding'):
                encodings.add(site['flagEncoding'])
            if site.get('stopLine'):
                propagation = True
            if delegate := site.get('delegate'):
                targets = [peer for peer in members if peer != cid and
                           delegate['target'] in view.rows[peer]['advisory'].get('published', ())]
                if len(targets)==1:
                    site['delegateWriter'] = view.rows[targets[0]]['path']
                    guarded.add(cid)
    # Evidence on one branch cannot settle an entire multi-writer group.
    if len(encodings)>1:
        return 'FLAG_ENCODING_DIVERGENCE'
    if len(members)==2 and len(guarded)==1 and all(s.get('delegateWriter') for s in members[next(iter(guarded))]):
        return 'GUARDED_DELEGATION_CANDIDATE'
    return 'PROPAGATION_GUARD_OBSERVED' if propagation else 'MULTIPLE_WRITERS_UNRESOLVED'


def declared_move_review(view, origin, limit):
    rows = []
    for move in view.rows[origin]['advisory'].get('declaredDataMoves', ()):
        target = move['target']
        namespace = target.split('.')[0]
        contexts = []
        for cid, row in view.rows.items():
            facts = row['advisory']
            refs = [u for u in facts.get('uses', ()) if u[0] == target]
            if refs and namespace in facts.get('published', ()):
                contexts.append(dict(**view.locate(cid),writtenReferences=len(refs)))
        contexts.sort(key=lambda r: r['path'])
        source = delegation_review(view, origin, move['predecessor'], limit)
        source.pop('assessment')  # A data move is not a guarded function delegation.
        rows.append(dict(move, predecessorUse=source, targetNamespaceContexts=contexts[:limit],
                         targetNamespaceContextCount=len(contexts),
                         targetContextState='REFERENCE_CONTEXT_ONLY' if len(contexts)==1 else 'UNRESOLVED',
                         retirementEstablished=False, targetOwnershipEstablished=False,
                         semanticEquivalenceEstablished=False, measurementCredit=False))
    return rows


def ownership_review(view, origin, limit):
    """Summarize the existing guarded routes and same-state writers without assigning ownership."""
    facts = {cid:dict(symbols=row['advisory'].get('symbols', []),
                      storageWrites=[s for s in row['advisory'].get('operations', ())
                                     if s.get('keySha256') and s['operation'] in ('write-json','setItem','removeItem')])
             for cid,row in view.rows.items()}
    routes = []
    if any(s.get('ownerRoute',{}).get('annotationLine') for s in facts[origin]['symbols']):
        for group in guarded_owner_routes(view.rows, facts):
            route = group['ownerRoute']
            if route['predecessor'] != origin or 'annotationLine' not in route:
                continue
            routes.append(dict(predecessor=group['key'], successor=view.locate(route['successor']),
                               retirementEstablished=False, **delegation_review(view,origin,group['key'],limit),
                               **{k:v for k,v in route.items()
                                                              if k not in ('predecessor','successor')}))
    # Mutating and clearing a key can be competing responsibilities even when the methods differ.
    writers = defaultdict(lambda:defaultdict(list))
    context = {(cid,s['line'],s['column']):{k:s[k] for k in ('stopLine','delegate','flagEncoding') if s.get(k)}
               for cid, f in facts.items() for s in f['storageWrites']}
    for group in storage_write_groups(view.rows, facts):
        if group['disposition'] == 'TEST_CANDIDATE':
            continue
        for site in group['sites']:
            writers[group['family'],group['scope']][site['cell']].append(
                dict(line=site['line'],column=site['column'],operation=group['operation'],
                     **context[site['cell'],site['line'],site['column']]))
    shared = []
    for (family,key), members in writers.items():
        if origin not in members or len(members) < 2:
            continue
        ordered = sorted(members, key=lambda cid:(cid != origin, view.rows[cid]['path']))
        shared.append(dict(family=family,keySha256=key,coordination=writer_context(view,members),
                           ownershipEstablished=False,writerCount=len(members),
                           writers=[dict(**view.locate(cid),sites=members[cid][:limit],siteCount=len(members[cid]))
                                    for cid in ordered[:limit+1]]))
    shared.sort(key=lambda group:(-group['writerCount'],group['family'],group['keySha256']))
    moves = declared_move_review(view,origin,limit)
    return dict(supersession=routes[:limit],supersessionCount=len(routes),
                declaredDataMoves=moves[:limit],declaredDataMoveCount=len(moves),
                sharedWriters=shared[:limit],sharedWriterCount=len(shared))
