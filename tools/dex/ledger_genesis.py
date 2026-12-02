"""Build a portable draft ledger from independently reconciled Genesis evidence."""
from pathlib import Path
from collections import Counter
from contextlib import closing
import argparse
import hashlib
import json
import sqlite3
import sys
import uuid
from snapshot import git, snapshot
from identity import NAMESPACE
from classification import classify
from ledger import reconcile, seed, validate
from taxonomy import refine


def canonical(obj):
    return (json.dumps(obj,sort_keys=True,ensure_ascii=True,separators=(',',':'))+'\n').encode()


def profiles_from_draft(commit, tree, entries, draft):
    """Reconcile classification against the preserved draft ledger's exact snapshot."""
    validate(draft)
    if (draft['commit'], draft['tree']) != (commit, tree):
        raise ValueError('Ledger snapshot mismatch')
    records = {r['path']:r for r in draft['records'] if r['state']=='active'}
    if set(records) != {entry.path for entry in entries}:
        raise ValueError('Ledger path coverage mismatch')
    profiles = []
    for entry in entries:
        record = records[entry.path]
        if (record['oid'], record['mode']) != (entry.oid, entry.mode):
            raise ValueError('Ledger object mismatch: '+entry.path)
        subsystem, category, placement, basis = classify(entry)
        category, placement, basis = refine(entry.path, category, placement, basis)
        profiles.append(dict(id=record['id'],path=entry.path,category=category,placement=placement,
                             basis=basis,subsystem=subsystem,assessment='not-assessed'))
    return profiles


def reconcile_branches(repo, base_path, left_path, right_path, ref, output):
    """Build a verified draft from compatible branch histories and a committed merge."""
    histories = []
    for file in (base_path,left_path,right_path):
        draft = json.loads(file.read_bytes())
        commit,tree,entries = snapshot(repo,draft['commit'])
        profiles_from_draft(commit,tree,entries,draft)
        histories.append(draft)
    base,left,right = histories
    sides = [left['commit'],right['commit']]
    if sides[0] == sides[1] or git(repo,'merge-base','--all',*sides).decode().splitlines() != [base['commit']]:
        raise ValueError('Branch merge base must match the single verified common draft')
    commit,tree,entries = snapshot(repo,ref)
    parents = git(repo,'show','-s','--format=%P',commit).decode().split()
    if len(parents) != 2 or set(parents) != set(sides):
        raise ValueError('Verify the exact two-parent merge candidate first')
    ledger,events = reconcile(*histories,commit,tree,entries)
    output = output.resolve()
    if output.is_relative_to(repo.resolve()):
        raise ValueError('Draft merge evidence must be outside the checkout')
    output.mkdir(parents=True,exist_ok=False)
    (output/'identity-ledger-draft.json').write_bytes(canonical(ledger))
    (output/'lineage-merge-events.json').write_bytes(canonical(events))
    summary = dict(commit=commit,tree=tree,parents=parents,base=base['commit'],records=len(ledger['records']),
                   events=len(events),identityIssuance='DRAFT_NOT_ISSUED',publicationQualification='HELD')
    (output/'summary.json').write_bytes(canonical(summary))
    print(f"DEX_LEDGER_MERGE_DRAFT records={summary['records']} events={len(events)}")
    return summary


def build(root, ref, dbpath, out):
    commit,tree,entries = snapshot(root,ref)
    if not entries: raise ValueError('Empty snapshot')
    with closing(sqlite3.connect(Path(dbpath).resolve().as_uri()+'?mode=ro&immutable=1',uri=True)) as db:
        db.row_factory=sqlite3.Row
        db.execute('PRAGMA trusted_schema=OFF')
        if db.execute('PRAGMA integrity_check').fetchall()[0][0]!='ok': raise ValueError('Registry integrity failed')
        meta=[tuple(x) for x in db.execute('SELECT commit_id,tree_id,schema_version FROM snapshot')]
        if meta!=[(commit,tree,1)]: raise ValueError('Registry snapshot mismatch')
        rows={r['path']:dict(r) for r in db.execute('SELECT * FROM cells')}
    if set(rows)!={e.path for e in entries}: raise ValueError('Registry path coverage mismatch')
    ids, profiles, counts = {}, [], Counter()
    for e in entries:
        r=rows[e.path]
        if (r['oid'],r['mode'],r['bytes'])!=(e.oid,e.mode,e.size):
            raise ValueError('Registry object mismatch: '+e.path)
        expected=str(uuid.uuid5(NAMESPACE,commit+'\0'+e.path))
        if r['identity_state']!='genesis-proposed' or r['id']!=expected:
            raise ValueError('Genesis identity mismatch: '+e.path)
        ids[e.path]=expected
        category,placement,basis=refine(e.path,r['category'],r['placement'],r['basis'])
        counts[category]+=1
        profiles.append(dict(id=expected,path=e.path,category=category,placement=placement,
                             basis=basis,subsystem=r['subsystem'],assessment='not-assessed'))
    draft=seed(commit,tree,entries,ids)
    out=Path(out);out.mkdir(parents=True,exist_ok=False)
    ledger_bytes=canonical(draft)
    (out/'identity-ledger-draft.json').write_bytes(ledger_bytes)
    with (out/'profiles.jsonl').open('xb') as f:
        for r in profiles: f.write(canonical(r))
    report=dict(status='DEX02_LEDGER_DRAFT_PASS',commit=commit,tree=tree,inventoryCount=len(entries),
                preservedIds=len(ids),categories=dict(counts),unclassified=counts['unclassified'],
                ledgerSha256=hashlib.sha256(ledger_bytes).hexdigest(),qualification='NOT_QUALIFIED',
                issuance='DRAFT_NOT_ISSUED',healthScore=None)
    (out/'summary.json').write_bytes(canonical(report))
    print('DEX02_LEDGER_DRAFT_PASS',json.dumps(report),flush=True)
    return report


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for a in ('repo','registry','out'): p.add_argument('--'+a,required=True,type=Path)
    p.add_argument('--ref',default='HEAD');a=p.parse_args()
    try: build(a.repo,a.ref,a.registry,a.out)
    except (ValueError,OSError,sqlite3.Error) as e: print('DEX02_ERROR',e,file=sys.stderr);sys.exit(1)
