"""Queue exact Git observations for an independent clause reviewer."""
from collections import defaultdict
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
from tempfile import TemporaryDirectory

from cell_review import CLAUSES, canonical, read_bounded, require, sha, unique_fields
from ledger import validate
from snapshot import git, snapshot

SCHEMA = 'eveos.dex.review-pack.v1'
REFERENCE_LIMIT = 64
BLOB_LIMIT = 1024 * 1024
CURSOR = re.compile(r'([a-f0-9]{64}):(0|[1-9][0-9]{0,8})')


def references(repo, commit, needle):
    try:
        raw = git(repo,'grep','-I','-F','-l','-z','-e',needle,commit,'--',
                  '*.js','*.mjs','*.cjs','*.py','*.json','*.ts','*.html','*.md','*.txt')
    except subprocess.CalledProcessError as error:
        if error.returncode != 1:
            raise
        raw = b''
    prefix = commit.encode('ascii')+b':'
    paths = []
    for entry in raw.split(b'\0'):
        if entry:
            require(entry.startswith(prefix), 'Unexpected Git literal reference record')
            paths.append(entry[len(prefix):].decode('utf-8'))
    return sorted(set(paths))


def row_for(repo,commit,entry,identity,aliases,by_path,statement_units=None):
    needle = PurePosixPath(entry.path).name
    matches = [path for path in references(repo,commit,needle) if path!=entry.path]
    limited = matches[:REFERENCE_LIMIT]
    raw = git(repo,'cat-file','blob',entry.oid) if entry.kind=='blob' and entry.size<=BLOB_LIMIT else None
    require(raw is None or len(raw)==entry.size, 'Git object size mismatch')
    if statement_units is not None:
        statement_units.add(entry, raw)
    source = None if raw is None else dict(sha256=sha(raw),
        physicalLines=None if b'\0' in raw else len(raw.splitlines()))
    deps = {path:dict(mode=by_path[path].mode,oid=by_path[path].oid) for path in [entry.path,*limited,*aliases]}
    result = {
        'id':identity,'path':entry.path,'mode':entry.mode,'oid':entry.oid,'bytes':entry.size,
        'source':source,'dependencies':deps,
        'literalReferenceCandidates':dict(needle=needle,matched=len(matches),paths=limited,
                                          truncated=len(matches)>len(limited),
                                          documentation=[p for p in limited if p.endswith('.md')],
                                          tests=[p for p in limited if p.startswith('test') or '/test' in p or 'smoke' in p or 'fixture' in p]),
        'sameObjectPaths':aliases,'clauses':{kind:'AWAITING_INDEPENDENT_SCOPE' for kind in sorted(CLAUSES)},
    }
    return result


def run(repo, ref, ledger_path, selected, cursor, batch_size, out, *, flow_parser=None):
    require(1<=batch_size<=64 and 0<len(selected)<=4096 and len(selected)==len(set(selected)),
            'Provide 1–4096 distinct paths and a batch size of 1–64')
    commit,tree,entries = snapshot(repo,ref)
    raw = read_bounded(ledger_path.absolute())
    ledger = json.loads(raw,object_pairs_hook=unique_fields)
    validate(ledger)
    require((ledger['commit'],ledger['tree'])==(commit,tree), 'Draft ledger snapshot mismatch')
    by_path = {entry.path:entry for entry in entries}
    active = {row['path']:row for row in ledger['records'] if row['state']=='active'}
    require({path:(row['mode'],row['oid']) for path,row in active.items()}==
            {entry.path:(entry.mode,entry.oid) for entry in entries}, 'Draft ledger inventory mismatch')
    require(set(selected)<=by_path.keys(), 'Review queue includes unknown path')
    manifest = dict(commit=commit,tree=tree,ledgerSha256=sha(raw),queue=selected)
    statement_units = None
    if flow_parser is not None:
        from review_pack_measurement import StatementUnits
        statement_units = StatementUnits(flow_parser)
        manifest['statementAnalyzer'] = statement_units.identity
    queue_digest = sha(canonical(manifest))
    offset = 0
    if cursor is not None:
        match = CURSOR.fullmatch(cursor)
        require(match and match[1]==queue_digest and int(match[2])<len(selected), 'Stale or invalid queue cursor')
        offset = int(match[2])
    end = min(offset+batch_size,len(selected))
    aliases = defaultdict(list)
    for entry in entries:
        aliases[entry.oid].append(entry.path)
    rows = [row_for(repo,commit,by_path[path],active[path]['id'],
                    [p for p in aliases[by_path[path].oid] if p!=path],by_path,statement_units)
            for path in selected[offset:end]]
    if statement_units is not None:
        measured = statement_units.finish()
        for row in rows:
            row['statementUnits'] = measured[row['path']]
    for row in rows:
        row['rowSha256'] = sha(canonical(row))
    batches = b''.join(canonical(row) for row in rows)
    summary = dict(schema=SCHEMA,status='PROPOSED_FOR_INDEPENDENT_REVIEW',**manifest,
                   queueSha256=queue_digest,index=offset,count=len(rows),remaining=len(selected)-end,
                   nextCursor=f'{queue_digest}:{end}' if end<len(selected) else None,
                   activePopulation=len(entries),healthScoresIssued=0,
                   artifactHashes={'observations.jsonl':sha(batches)},
                   limits=['Git basename matches are candidate references',
                           'Identical blobs do not establish interchangeable ownership',
                           'Analyzer or dependency completeness requires reviewer verification',
                           'No reviewed denominator or admission authority is supplied'])
    if statement_units is not None:
        summary['limits'].append('Direct-suite statement populations are narrower than the Dead Code Clause')
    out = out.resolve()
    require(not out.is_relative_to(repo.resolve()), 'Review pack output must be outside the checkout')
    out.mkdir(parents=True,exist_ok=False)
    (out/'observations.jsonl').write_bytes(batches)
    (out/'summary.json').write_bytes(canonical(summary))
    print(f'DEX_REVIEW_PACK proposed={len(rows)} remaining={summary["remaining"]}')
    return summary

def publish_packet(destination, artifacts):
    destination.parent.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory(prefix='.dex-cohort-packet-',dir=destination.parent) as temporary:
        staged = destination.__class__(temporary)/'packet'
        staged.mkdir()
        for name,data in artifacts.items():
            path = staged/name
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(data)
        if not destination.exists():
            try:
                staged.rename(destination)
                return
            except OSError:
                if not destination.is_dir():
                    raise
        require(destination.is_dir() and destination.resolve()==destination
                and all((destination/name).is_file() and (destination/name).resolve()==destination/name
                        and (destination/name).read_bytes()==data for name,data in artifacts.items())
                and {child.relative_to(destination).as_posix() for child in destination.rglob('*') if child.is_file()}==artifacts.keys(),
                'Existing cohort packet differs or is incomplete')
