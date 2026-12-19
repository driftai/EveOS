"""Read-only joined view of the pinned genesis evidence. No score issuance."""
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import zipfile
from ledger import validate
from snapshot import snapshot

BASE = '874e94b5eff431f5206a0a663bfd4d54ebc3e47b'
TREE = '76496fc1a139dea1bd2463a0094aa580569e5dec'
# Generated from the verified local receipts, not selected by latest filename.
RECEIPTS = {
    'ledger': ('EveOS-DEX02-Ledger-e0d868a72462.zip', '378e81c29bf74608d8f0cf28901a0cbf9e20c6f0141b1d1c61577c8c2d4d32bc'),
    'discovery': ('EveOS-DEX03C-Discovery-ce57551ec4f1.zip', '4b6c087e77fd8aaf4383bc0a2c3270b199f6ce2aea07254f97c12ffa0f823bea'),
    'review': ('EveOS-DEX04E-ReviewWorkbench-fe6640c38184.zip', '1e4120d580b9af80e30ae34b69975e1554e77945cb8abf3b2274194113e117c4'),
    'bounds': ('EveOS-DEX04G-ClauseBounds-9a63cc232fb5.zip', '839b0cf0bc6179fc04e35311f8eb35dac6a30862116c8846a34ce09d5400b32a'),
    'renewal': ('EveOS-DEX04H-HeldRenewal-0e15a36facc6.zip', 'fc33246af5d59171135d867eca2300f5767d374b29fd135c7536bbbf152fa428'),
}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def canonical(obj):
    return (json.dumps(obj, sort_keys=True, separators=(',', ':'), ensure_ascii=False)+'\n').encode()


def bundle(diag, key, prefix):
    name, expected = RECEIPTS[key]
    path = diag/name
    require(path.is_file() and not path.is_symlink(), 'Missing receipt: '+name)
    raw = path.read_bytes()
    require(sha(raw) == expected, 'Receipt hash mismatch: '+name)
    import io
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        require(len(z.namelist()) == len(set(z.namelist())), 'Duplicate archive entry')
        s = json.loads(z.read(prefix+'/summary.json'))
        r = json.loads(z.read('receipt.json'))
        require(r['summary'] == s, 'Receipt summary mismatch')
        require((s.get('commit', s.get('base')), s['tree']) == (BASE, TREE), 'Baseline mismatch')
        hashes = s.get('artifactHashes', {'identity-ledger-draft.json': s.get('ledgerSha256')})
        a = {n:z.read(prefix+'/'+n) for n in hashes}
        require(all(sha(a[n]) == v for n,v in hashes.items()), 'Artifact mismatch')
        return s,a


def indexed(rows, field='id'):
    result = {r[field]:r for r in rows}
    require(len(result) == len(rows), 'Duplicate '+field)
    return result


class Workbench:
    def __init__(self, diag):
        ls, la = bundle(diag, 'ledger', 'ledger')
        ds, da = bundle(diag, 'discovery', 'discovery')
        rs, ra = bundle(diag, 'review', 'assessment')
        bs, ba = bundle(diag, 'bounds', 'assessment')
        hs, ha = bundle(diag, 'renewal', 'renewal')
        self.ledger = validate(json.loads(la['identity-ledger-draft.json']))
        self.nodes = indexed(self.ledger['records'])
        self.by_path = indexed(self.ledger['records'], 'path')
        self.graph = json.loads(da['graph.json'])
        self.contexts = json.loads(da['contexts.json'])
        self.bounds = indexed([json.loads(l) for l in ba['clause-bounds.jsonl'].splitlines()])
        g = indexed(self.graph['nodes'])
        require(len(g) == len(self.nodes) == len(self.bounds) == ls['inventoryCount'] == 5241, 'Population mismatch')
        require(g.keys() == self.nodes.keys() == self.bounds.keys(), 'Identity set mismatch')
        for i,r in self.nodes.items():
            b,n = self.bounds[i],g[i]
            require((r['path'],r['oid'],r['mode']) == (n['path'],n['oid'],n['mode']) == (b['path'],b['revision'],b['mode']), 'Revision mismatch')
            require(r['state']=='active' and b['qualification']=='NOT_QUALIFIED' and b['healthScore'] is None, 'Unexpected admission')
            require(sha(canonical({k:v for k,v in b.items() if k!='evidenceFingerprint'}))==b['evidenceFingerprint'], 'Cell evidence mismatch')
        require(rs['evidenceFingerprint'] in bs['priorEvidenceFingerprints'] and hs['priorEvidenceFingerprint']==bs['evidenceFingerprint'], 'Evidence chain mismatch')
        require(hs['discoveryGraphSha256']==ds['artifactHashes']['graph.json'], 'Renewal graph mismatch')
        require(self.nodes[hs['cellId']]['oid']==hs['originalRevision'], 'Renewal revision mismatch')
        self.edges = defaultdict(list)
        seen=set()
        for e in self.graph['edges']:
            a,b,k=e['source'],e['target'],e['kind'];key=(a,b,k)
            require(a in g and b in g and key not in seen,'Invalid relationship');seen.add(key)
            self.edges[a].append(e)
            if a!=b:self.edges[b].append(e)
        contexts=indexed(self.contexts['contexts']); self.memberships=defaultdict(list)
        for m in self.contexts['memberships']:
            require(m['cell'] in g and m['context'] in contexts,'Invalid membership')
            self.memberships[m['cell']].append(dict(context=contexts[m['context']]['label'],kind=m['kind']))
        self.review=defaultdict(list)
        packets=json.loads(ra['review-packets.json']); claims=json.loads(ra['review-claims.json'])
        self.packets=packets; self.claims=indexed(claims,'groupId')
        packet_index=indexed(packets,'groupId')
        require(all(k in packet_index and c['packetFingerprint']==packet_index[k]['packetFingerprint'] for k,c in self.claims.items()),'Review binding mismatch')
        for p in packets:
            for i in {m['id'] for m in p['members']}:
                require(i in g,'Invalid review member');self.review[i].append(p['groupId'])
        self.queues=json.loads(ba['review-queues.json']);self.renewal=hs
        require(all(len(v)==len(set(v)) and set(v)<=g.keys() for v in self.queues.values()),'Invalid queue')
        self.summaries=(ls,ds,rs,bs,hs)

    def verify_repo(self, repo):
        c,t,entries=snapshot(repo)
        require((c,t)==(BASE,TREE),'Genesis evidence is historical for this HEAD; requalification required')
        require(len(entries)==len(self.by_path) and all(e.path in self.by_path and (e.oid,e.mode)==(self.by_path[e.path]['oid'],self.by_path[e.path]['mode']) for e in entries),'Git inventory mismatch')

    def status(self):
        return dict(schema='eveos.dex.integrated-workbench.v1',base=BASE,tree=TREE,records=len(self.nodes),
                    relationships=len(self.graph['edges']),contexts=len(self.contexts['contexts']),
                    memberships=len(self.contexts['memberships']),cloneGroups=len(self.packets),
                    triagedGroups=self.summaries[2]['triagedGroups'],reviewQueues={k:len(v) for k,v in sorted(self.queues.items())},
                    heldRenewals=1,issuedIdentities=0,healthScoresIssued=0,qualification='NOT_QUALIFIED',
                    blockers=['durable identity issuance','required clause scoring and coverage','cross-snapshot reassessment','existing gate integration'])

    def cell(self, key):
        r=self.nodes.get(key) or self.by_path.get(key)
        require(r is not None,'Unknown identity or exact path')
        i=r['id'];return dict(identity=r,assessment=self.bounds[i],relationships=self.edges[i],
                    memberships=self.memberships[i],reviewGroups=sorted(self.review[i]),
                    reviewClaims=[self.claims[g] for g in sorted(self.review[i]) if g in self.claims],
                    reviewQueues=sorted(k for k,v in self.queues.items() if i in v),
                    heldRenewal=self.renewal if i==self.renewal['cellId'] else None)

    def search(self, term, limit=30):
        require(1<=limit<=1000 and bool(term),'Search requires a term and limit 1..1000')
        term=term.casefold()
        return [dict(id=r['id'],path=r['path']) for r in sorted(self.nodes.values(),key=lambda x:x['path']) if term in r['path'].casefold() or term==r['id']][:limit]
