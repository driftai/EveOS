"""Evidence-only calibration: no scalar health score, supersession or admission by heuristic."""
from collections import Counter, defaultdict
import hashlib
import json


def canonical(obj):
    return (json.dumps(obj, sort_keys=True, ensure_ascii=True, separators=(',', ':'))+'\n').encode()


def fingerprint(obj):
    return hashlib.sha256(canonical(obj)).hexdigest()


def require(ok, message):
    if not ok:
        raise ValueError(message)


def indexed(rows, key):
    result = {r[key]: r for r in rows}
    require(len(result) == len(rows), 'Duplicate '+key)
    return result


def member_key(packet):
    return sorted((m['id'], m['path'], m['revision'], m['ordinal'], m['startLine'], m['endLine'])
                  for m in packet['members'])


def continuity(old_packets, claims, current_packets, impact_ids=(), context_ids=()):
    old = indexed(old_packets, 'groupId')
    current = indexed(current_packets, 'groupId')
    result = []
    for group, claim in sorted(indexed(claims, 'groupId').items()):
        prior = old[group]
        require(claim['packetFingerprint'] == prior['packetFingerprint'], 'Historical claim packet mismatch')
        now = current.get(group)
        same = bool(now and prior['kind'] == now['kind'] and prior['partition'] == now['partition']
                    and member_key(prior) == member_key(now))
        ids = {m['id'] for m in prior['members']}
        result.append(dict(groupId=group, originalClaimFingerprint=claim['claimFingerprint'],
                           historicalDisposition=claim['disposition'], memberRevisionAndSpanUnchanged=same,
                           currentPacketFingerprint=now['packetFingerprint'] if now else None,
                           directImpact=bool(ids.intersection(impact_ids)),
                           affectedContext=bool(ids.intersection(context_ids)),
                           state='REVIEW_REQUIRED' if same else 'STALE_OR_MISSING',
                           currentClaimIssued=False))
    return result


def calibrate(rows, packets, tree, ledger, graph):
    """Group-level review work; bounds apply ONLY to the named measured population."""
    by_id = indexed(rows, 'id'); cells = indexed(ledger['records'], 'id')
    nodes = indexed(graph['nodes'], 'id')
    require(ledger['tree'] == graph['tree'] == tree, 'Snapshot mismatch')
    require(by_id.keys() == nodes.keys() == {i for i,r in cells.items() if r['state']=='active'}, 'Inventory mismatch')
    require(len({r['path'] for r in rows}) == len(rows), 'Duplicate path')
    groups = defaultdict(set); supersession_groups = defaultdict(set); investigations = []
    for group, packet in sorted(indexed(packets, 'groupId').items()):
        members = packet['members']
        for m in members:
            row = by_id[m['id']]
            require((m['path'],m['revision']) == (row['path'],row['revision']), 'Stale member')
            groups[m['id']].add(group)
        if packet['partition'] == 'source' and len({m['id'] for m in members}) >= 2:
            for m in members: supersession_groups[m['id']].add(group)
            investigations.append(dict(groupId=group, packetFingerprint=packet['packetFingerprint'],
                members=member_key(packet), state='FUNCTIONAL_OVERLAP_REVIEW', direction=None,
                supersessionConfirmed=False, required=['compare responsibilities and contracts',
                'identify authoritative replacement and all consumers', 'verify migration and behavior',
                'independent admission of exact revision']))
    outputs = []; counts = defaultdict(Counter); totals = defaultdict(Counter)
    for i, row in sorted(by_id.items()):
        cell = cells[i]; node = nodes[i]
        require((row['path'],row['revision'],row['mode']) == (cell['path'],cell['oid'],cell['mode']) ==
                (node['path'],node['oid'],node['mode']), 'Revision mismatch')
        require(row['qualification']=='NOT_QUALIFIED' and row['healthScore'] is None, 'Unexpected qualification')
        c = row['clauses']; require(set(c)=={'dead-code','dead-file','dup-code','outdated-code'}, 'Clause inventory')
        require(all(v['score'] is None for v in c.values()), 'Unexpected health score')
        dc,df,du,ob = (c[k] for k in ('dead-code','dead-file','dup-code','outdated-code'))
        n,u,unknown = dc['sites'],dc['unreachable'],dc['unknown']
        require(type(n) is type(u) is type(unknown) is int and 0 <= u <= n and u+unknown==n, 'Bad site partition')
        d,m = du['eligibleDefinitions'],du['matchingDefinitions']
        require(type(d) is type(m) is int and 0<=m<=d, 'Bad definition partition')
        require(not dc['removableCodeConfirmed'] and not du['redundancyConfirmed'] and not ob['supersessionConfirmed'], 'Unqualified semantic claim')
        require(du['candidateGroups']==len(groups[i]), 'Group count mismatch')
        role_count=len(df['registeredRoles'])
        scope=row['partition'] or 'other'
        # Fractions are exact, and cannot be averaged across unlike denominators.
        metrics=dict(directUnreachable=dict(numerator=u,denominator=n,unknown=unknown,
                    state=dc['state'],scope=dc['scope'],reachableRange=[0,n-u] if n else None),
                    structuralOverlap=dict(numerator=m,denominator=d,state=du['state'],
                    exactObjectPeer=du['exactObjectPeer'],candidateGroups=len(groups[i])),
                    declaredRoles=dict(count=role_count,state=df['state'],executionProven=False),
                    supersession=dict(state='OVERLAP_REVIEW_REQUIRED' if supersession_groups[i] and scope=='source' else 'UNASSESSED',
                    candidateGroups=sorted(supersession_groups[i]) if scope=='source' else [],confirmed=False))
        record=dict(id=i,path=row['path'],revision=row['revision'],tree=tree,partition=scope,
                    sourceEvidenceFingerprint=row['evidenceFingerprint'],metrics=metrics,
                    healthScore=None,qualification='NOT_QUALIFIED')
        record['fingerprint']=fingerprint(record); outputs.append(record)
        for k,v in metrics.items(): counts[k][v['state']]+=1
        totals[scope].update(sites=n,unreachable=u,unknown=unknown,eligibleDefinitions=d,matchingDefinitions=m,roles=role_count)
    summary=dict(tree=tree,records=len(outputs),stateCounts={k:dict(v) for k,v in counts.items()},
                 populationTotals={k:dict(v) for k,v in totals.items()},
                 supersessionReviewGroups=len(investigations),healthScoresIssued=0,
                 publicationQualification='NOT_QUALIFIED',identityIssuance='DRAFT_NOT_ISSUED')
    return outputs,investigations,summary
