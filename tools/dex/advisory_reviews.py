"""Replay source-bound advisory findings without exercising admission authority."""
import json
from pathlib import PurePosixPath
import re

from cell_review import CLAUSES, CRITICALITY, HEX, canonical, read_bounded, require, sha, unique_fields
from snapshot import git

SCHEMA='eveos.dex.advisory-review-plan.v1'
DISPOSITIONS={'intentional-redundancy','complementary','compatibility-preservation','avoidable-duplication',
              'confirmed-supersession','fragmented-ownership','contract-divergence','unresolved'}
CONFIDENCE={'bounded-static','observed-fixture','unknown'}


def evidence(root, binding):
    relative=PurePosixPath(binding['path'])
    require(not relative.is_absolute() and relative.parts and '..' not in relative.parts
            and '\\' not in binding['path'] and ':' not in binding['path'] and HEX.fullmatch(binding['sha256']),
            'Invalid advisory evidence path or digest')
    path=root.joinpath(*relative.parts)
    require(path.resolve()==path,'Advisory evidence path must remain inside its exact directory')
    require(sha(read_bounded(path))==binding['sha256'],'Advisory evidence digest differs')
    return {'path':relative.as_posix(),'sha256':binding['sha256']}


def verified_cell(view, binding):
    cid=view.identify(binding['path'])
    row=view.locate(cid)
    require(row['revision']==binding['revision'],'Advisory assessment source revision changed')
    return row


def build(repo, view, plan, evidence_root):
    root=evidence_root.absolute()
    require(root.is_dir() and root.resolve()==root,'Use an exact external evidence directory')
    raw=read_bounded(plan.absolute())
    source=json.loads(raw,object_pairs_hook=unique_fields)
    require(source['schema']==SCHEMA and (source['commit'],source['tree'])==(view.commit,view.tree)
            and source['scorecardSha256']==view.scorecard_sha256,'Review plan belongs to a stale advisory snapshot')
    items=source['items']
    require(isinstance(items,list) and 0<len(items)<=48,'Use one to 48 advisory investigations per batch')
    groups={group['id']:group for group in view.candidates['groups']}
    seen=set()
    output=[]
    for item in items:
        label, clause = item['key'],item['clause']
        require(re.fullmatch(r'[a-z0-9][a-z0-9-]{1,63}',label) and label not in seen and clause in CLAUSES,
                'Invalid or repeated advisory finding key or clause')
        seen.add(label)
        cells=[verified_cell(view,binding) for binding in item['cells']]
        require(0<len(cells)<=96 and len({row['id'] for row in cells})==len(cells),'Invalid advisory cell scope')
        group=item.get('candidateGroup')
        if group is not None:
            require(group in groups and set(groups[group]['members'])=={cell['id'] for cell in cells},
                    'Adjudication must cover the exact candidate group')
        require(item['disposition'] in DISPOSITIONS and item['confidence'] in CONFIDENCE
                and item['criticality'] in CRITICALITY,'Invalid advisory finding disposition')
        fields=('population','responsibilities','contracts','sideEffects','platformLimits','uncertainty','nextAction')
        require(all(isinstance(item[field],str) and 8<=len(item[field].strip())<=2000 for field in fields),
                'Advisory finding needs bounded responsibilities, contracts and uncertainty')
        proofs=[evidence(root,value) for value in item['proofs']]
        tests=[verified_cell(view,value) for value in item['tests']]
        require(proofs and len(proofs)<=16 and len(tests)<=24,'Invalid advisory finding evidence bounds')
        require(item['confidence']!='observed-fixture' or tests,'Fixture claims require exact tracked test sources')
        repair=item.get('remediation')
        if repair:
            require(re.fullmatch(r'[0-9a-f]{40}',repair['beforeCommit']) and repair['beforeCommit']!=view.commit
                    and repair['before'] and repair['after'] and tests,
                    'Include before and after evidence and a tracked regression check')
            git(repo,'merge-base','--is-ancestor',repair['beforeCommit'],view.commit)
            revisions={row['path']:row['revision'] for row in cells}
            require(repair['path'] in revisions,'Remediation path is outside the reviewed scope')
            previous=git(repo,'rev-parse','--verify',repair['beforeCommit']+':'+repair['path']).decode().strip()
            require(previous==repair['beforeRevision'] and previous!=revisions[repair['path']],
                    'Remediation must bind the prior and changed source revisions')
            repair=dict(repair,before=evidence(root,repair['before']),after=evidence(root,repair['after']))
        stable=sha(canonical([clause,label,sorted(row['id'] for row in cells)]))
        ids={row['id'] for row in cells}
        consumers={edge['source'] for cid in ids for edge in view.incoming[cid]}-ids
        contexts={context for cid in ids for context in view.memberships[cid]}
        output.append(dict(id=stable,key=label,clause=clause,cells=cells,candidateGroup=group,proofs=proofs,
            tests=tests,disposition=item['disposition'],confidence=item['confidence'],criticality=item['criticality'],
            remediation=repair,consumerCandidates=[view.locate(cid) for cid in sorted(consumers)],
            functionalContexts=sorted(contexts),**{field:item[field] for field in fields}))
    return view.result(schema='eveos.dex.advisory-review.v1',planSha256=sha(raw),findings=output,
                       authority='PRODUCER_ADVISORY',admission='HELD')
