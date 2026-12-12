"""Build the searchable draft cell registry from exact ledger and cohort evidence."""
from collections import Counter
from contextlib import closing
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

from cell_review import CLAUSES, canonical, require, sha
from cohort_packet import CohortSource, ROLE_PACKET, external, verified_packet
from ledger_genesis import profiles_from_draft
from registry import build as build_inventory

SCHEMA = """
CREATE TABLE evidence (
    ledger_sha256 TEXT NOT NULL,
    authority TEXT NOT NULL CHECK (authority = 'PRODUCER_DRAFT'),
    clause_count INTEGER NOT NULL
);
CREATE TABLE lineage (
    id TEXT PRIMARY KEY, path TEXT NOT NULL, oid TEXT NOT NULL, mode TEXT NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('active','retired')), born TEXT NOT NULL, retired TEXT
);
CREATE TABLE parent_ids (
    child TEXT NOT NULL REFERENCES lineage(id), parent TEXT NOT NULL REFERENCES lineage(id),
    PRIMARY KEY(child,parent)
);
CREATE TABLE producer_assessments (
    cell TEXT NOT NULL REFERENCES cells(id),
    clause TEXT NOT NULL, disposition TEXT NOT NULL
      CHECK (disposition IN ('READY_FOR_REVIEW','UNRESOLVED','FINDING')),
    assessment_id TEXT NOT NULL UNIQUE, scope_sha256 TEXT NOT NULL, packet_sha256 TEXT NOT NULL,
    release_sha256 TEXT, unit_method TEXT NOT NULL, unresolved_units INTEGER NOT NULL,
    PRIMARY KEY(cell,clause)
);
CREATE VIEW assessment_queue AS
    SELECT cells.path, cells.oid AS revision, producer_assessments.*
    FROM producer_assessments JOIN cells ON producer_assessments.cell = cells.id;
"""


def assessment_rows(repo, commit, ledger_path, parser, cohorts, ledger_sha256, *, source=None, expected_order=None, accepted=None):
    rows,order = [],[]
    accepted = set() if accepted is None else accepted
    for directory,pin,*manifest_binding in cohorts:
        packet,_,*plans = verified_packet(repo,commit,ledger_path,directory,pin,flow_parser=parser,source=source,
                                          include_plan=expected_order is not None)
        require(packet['schema']==ROLE_PACKET and packet['ledgerSha256']==ledger_sha256,
                'Cell registry requires exact source-based producer packets')
        require(not manifest_binding or manifest_binding==[packet['scopeSha256'],len(packet['cells'])],
                'Producer manifest scope or cell count differs from the verified packet')
        if plans:
            by_path={cell['path']:cell['id'] for cell in packet['cells']}
            order.extend(by_path[row['path']] for row in plans[0]['cells'])
        for cell in packet['cells']:
            require(cell['id'] not in accepted and set(cell['clauses'])==CLAUSES,
                    'Duplicate cell or incomplete clauses in registry packets')
            accepted.add(cell['id'])
            for kind,clause in sorted(cell['clauses'].items()):
                rows.append((cell['id'],kind,clause['disposition'],clause['assessmentId'],
                             clause['scopeFingerprint'],pin,packet['releaseSha256'],clause['populationMethod'],
                             sum(row['result']=='UNKNOWN' for row in clause['observations'].values())))
    require(expected_order is None or sha(canonical(order))==expected_order,
            'Producer manifest does not cover its exact ordered population')
    return rows


def build(repo, ref, ledger_path, ledger_pin, output, *, parser=None, cohorts=(), producer_runs=()):
    output = external(output,repo)
    require(output.parent.is_dir() and not output.exists(),'Cell registry needs a fresh external filename')
    source = CohortSource(repo,ref,ledger_path)
    ledger,entries,digest = source.ledger,source.entries,source.digest
    require(digest==ledger_pin,'Cell registry ledger pin differs')
    commit,tree = ledger['commit'],ledger['tree']
    profiles = {row['path']:row for row in profiles_from_draft(commit,tree,entries,ledger)}
    rows = [(profiles[e.path]['id'],e.path,e.oid,e.mode,e.size,profiles[e.path]['subsystem'],
             profiles[e.path]['category'],profiles[e.path]['placement'],'draft-ledger',
             profiles[e.path]['basis'],None,'not-assessed') for e in entries]
    accepted=set()
    clauses = assessment_rows(repo,ref,ledger_path,parser,cohorts,digest,source=source,accepted=accepted)
    if producer_runs:
        from producer_batches import manifest_cohorts
        for directory,pin in producer_runs:
            packets,order=manifest_cohorts(directory,pin,source)
            clauses.extend(assessment_rows(repo,ref,ledger_path,parser,packets,digest,source=source,
                                           expected_order=order,accepted=accepted))
    records = ledger['records']
    with TemporaryDirectory(prefix='dex-cell-registry-',dir=output.parent) as temporary:
        staged = Path(temporary)/'registry.sqlite3'
        build_inventory(staged,commit,tree,rows)
        with closing(sqlite3.connect(staged)) as db, db:
            db.execute('PRAGMA foreign_keys=ON')
            db.executescript(SCHEMA)
            db.execute('INSERT INTO evidence VALUES (?,?,?)',(digest,'PRODUCER_DRAFT',len(CLAUSES)))
            db.executemany('INSERT INTO lineage VALUES (?,?,?,?,?,?,?)',[
                (r['id'],r['path'],r['oid'],r['mode'],r['state'],r['born'],r.get('retired')) for r in records])
            db.executemany('INSERT INTO parent_ids VALUES (?,?)',[
                (r['id'],parent) for r in records for parent in r.get('parents',[])])
            db.executemany('INSERT INTO producer_assessments VALUES (?,?,?,?,?,?,?,?,?)',clauses)
            require(db.execute('PRAGMA integrity_check').fetchall()==[('ok',)]
                    and not db.execute('PRAGMA foreign_key_check').fetchall(),
                    'Cell registry integrity or reference check failed')
            active = db.execute("SELECT id,path,oid,mode FROM lineage WHERE state='active' ORDER BY id").fetchall()
            require(active==sorted(row[:4] for row in rows),'Registry lineage differs from the active inventory')
            require(db.execute('SELECT count(*) FROM assessment_queue').fetchone()==(len(clauses),),
                    'Registry clause projection is incomplete')
        digest_db = sha(staged.read_bytes())
        os.link(staged,output)
    return dict(schema='eveos.dex.cell-registry.v1',commit=commit,tree=tree,ledgerSha256=digest,
                registrySha256=digest_db,activeCells=len(rows),reservedIdentities=len(records)-len(rows),
                producerClauses=dict(sorted(Counter(row[2] for row in clauses).items())),
                unassessedClauses=len(rows)*len(CLAUSES)-len(clauses),authority='PRODUCER_DRAFT',
                independentlyAdmittedCells=0)
