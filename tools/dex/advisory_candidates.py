"""Bounded advisory candidate grouping, without assessment credit."""
from collections import Counter, defaultdict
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


def operation_peers(view, origin, limit):
    """Match named parameter flow, fixed intervals and codec/storage direction."""
    row = view.rows[origin]
    anchors = defaultdict(list)
    for site in row['advisory'].get('operations', ()):
        anchors[operation_key(site)].append(site)
    peers = []
    for cid, other in view.rows.items():
        if cid == origin or (row['category']=='test-candidate') != (other['category']=='test-candidate'):
            continue
        matches = {}
        for site in other['advisory'].get('operations', ()):
            key = operation_key(site)
            if key not in anchors:
                continue
            anchor = next((a for a in anchors[key] if a.get('keySha256') == site.get('keySha256')), anchors[key][0])
            same_key = bool(site.get('keySha256') and anchor.get('keySha256') == site['keySha256'])
            if key not in matches or same_key and not matches[key]['sameLiteralKey']:
                matches[key] = dict(operation=site['operation'],origin=anchor,peer=site,sameLiteralKey=same_key)
        if matches:
            ordered = sorted(matches.values(),key=lambda m:(not m['sameLiteralKey'],m['peer']['line']))
            peers.append(dict(**view.locate(cid),overlap=ordered[:limit],matchCount=len(matches),
                              sharedKeys=sum(m['sameLiteralKey'] for m in ordered)))
    peers.sort(key=lambda p:(-p['sharedKeys'],-p['matchCount'],p['path']))
    return peers[:limit], len(peers)
