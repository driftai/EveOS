"""Apply the native scorecard to a resumable working copy of the draft registry."""
from collections import Counter, defaultdict
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from time import perf_counter

from advisory_health import pending_independent_review_rows
from advisory_query import MAX_SCORECARD_BYTES
from bulk_methods import NEXT_EVIDENCE, documentation_backlinks, group_index, project
from cell_review import CLAUSES, HEX, canonical, require, sha, unique_fields
from cohort_packet import external
from registry import connect_readonly
from role_obligations import declared_file_uses, documented_operator_uses
from snapshot import snapshot

SCHEMA = "eveos.dex.bulk-assessment.v1"
MAX_REGISTRY_BYTES = 128 * 1024 * 1024
BASE_TABLES = ('snapshot','cells','evidence','lineage','parent_ids','producer_assessments')
EXTENSION = """
CREATE TABLE bulk_checkpoint(
    singleton INTEGER PRIMARY KEY CHECK(singleton=1), binding BLOB NOT NULL,
    last_cell TEXT NOT NULL, processed_cells INTEGER NOT NULL CHECK(processed_cells>=0)
);
CREATE TABLE bulk_clause_policy(clause TEXT PRIMARY KEY, next_evidence TEXT NOT NULL);
CREATE TABLE bulk_witnesses(digest TEXT PRIMARY KEY, body BLOB NOT NULL);
CREATE TABLE bulk_clause_evidence(
    cell TEXT NOT NULL REFERENCES cells(id), clause TEXT NOT NULL REFERENCES bulk_clause_policy(clause),
    status TEXT NOT NULL CHECK(status IN ('BOUNDED_MEASURED','BOUNDED_FINDING','CANDIDATE','UNRESOLVED')),
    measured_units INTEGER NOT NULL CHECK(measured_units>=0),
    witness_sha256 TEXT NOT NULL REFERENCES bulk_witnesses(digest),
    PRIMARY KEY(cell,clause)
);
CREATE INDEX bulk_evidence_witness ON bulk_clause_evidence(witness_sha256);
CREATE VIEW assessment_obligations AS
 SELECT c.id AS cell,c.path,c.oid AS revision,c.subsystem,c.category,p.clause,
        COALESCE(a.disposition,'UNASSESSED') AS producer_status,a.packet_sha256,
        CASE WHEN a.cell IS NOT NULL AND a.disposition<>'UNRESOLVED' THEN 'PRODUCER_PACKET'
             WHEN c.id>x.last_cell THEN 'PENDING'
             ELSE COALESCE(b.status,'UNRESOLVED') END AS bulk_status,
        COALESCE(b.measured_units,0) AS measured_units,b.witness_sha256,
        COALESCE(json_extract(CAST(w.body AS TEXT),'$.nextEvidence.action'),p.next_evidence) AS next_evidence
   FROM cells c CROSS JOIN bulk_clause_policy p CROSS JOIN bulk_checkpoint x
   LEFT JOIN producer_assessments a ON a.cell=c.id AND a.clause=p.clause
   LEFT JOIN bulk_clause_evidence b ON b.cell=c.id AND b.clause=p.clause
   LEFT JOIN bulk_witnesses w ON w.digest=b.witness_sha256;
"""


def pinned(path, digest, limit=MAX_SCORECARD_BYTES):
    require(isinstance(digest,str) and HEX.fullmatch(digest),'An exact SHA-256 pin is required')
    path = path.absolute()
    require(path.is_file() and path.resolve()==path,'Pinned bulk input must be a regular canonical file')
    with path.open('rb') as stream:
        raw = stream.read(limit+1)
    require(len(raw)<=limit and sha(raw)==digest,'Bulk input digest or size differs: '+path.name)
    return raw


def load_json(raw):
    return json.loads(raw,object_pairs_hook=unique_fields)


def scorecard_profiles(repo, commit, entries, directory, pin, inventory):
    summary = load_json(pinned(directory/'summary.json',pin))
    require(summary.get('advisory',{}).get('schema')=='eveos.dex.advisory.v1',
            'Bulk assessment requires a native advisory scorecard')
    advisory = summary['advisory']
    runtime = advisory.get('runtimeReceiptDigests', [])
    reports = advisory.get('nativeQualification', {}).get('reports', [])
    report_pins = {b['sha256']:b['profile'] for b in reports}
    require(len(runtime)==len(set(runtime)) and len(reports)==len(report_pins)
            and all(isinstance(pin,str) and HEX.fullmatch(pin) for pin in [*runtime,*report_pins]),
            'Bulk scorecard execution input digests differ')
    historical = advisory.get('nativeQualification', {}).get('historicalReports', [])
    historical_pins = {b['sha256']:(b['originalCommit'],b['originalTree']) for b in historical}
    require(len(historical)==len(historical_pins) and not historical_pins.keys() & report_pins.keys()
            and all(isinstance(pin,str) and HEX.fullmatch(pin) for pin in historical_pins),
            'Bulk historical report inventory differs')
    execution_inputs = (set(runtime), report_pins)
    hashes = summary['artifactHashes']
    raw = pinned(directory/'cell-scorecard.jsonl',hashes['cell-scorecard.jsonl'])
    require(sha(raw)==summary['cellRowsSha256'],'Scorecard cell artifact identities differ')
    groups = group_index(load_json(pinned(directory/'advisory-candidates.json',
        hashes['advisory-candidates.json'])),inventory.keys())
    backlinks,documents = {},{}
    if 'documentation-file-links.json' in hashes:
        artifact = 'documentation-file-links.json'
        documents = load_json(pinned(directory/artifact,hashes[artifact]))
        backlinks = documentation_backlinks(documents,inventory)
    authority = summary.get('independentAuthority') or {}
    reviews = authority.get('reviews',[authority] if authority else [])
    review_pins = {(item.get('reviewSha256'),item.get('scopeSha256')) for item in reviews}
    pending = {row['obligationSha256']:row for row in pending_independent_review_rows(summary)
               if 'obligationSha256' in row}
    declarations=declared_file_uses(repo,commit,entries)
    operator=documented_operator_uses(repo,entries,documents)
    results = {}
    for line in raw.splitlines():
        row = load_json(line)
        cell = row['id']
        actual = tuple(row[field] for field in ('path','revision','mode','subsystem','category'))
        require(cell not in results and inventory.get(cell)==actual,
                'Bulk scorecard cell differs from the pinned draft inventory')
        uses=(*declarations.get(row['path'],()),*operator.get(row['path'],()))
        results[cell] = project(row,groups.get(cell,{}),backlinks.get(cell,()),uses,commit=summary['commit'],review_pins=review_pins,pending=pending,
                                execution_inputs=execution_inputs,historical_pins=historical_pins)
    require(results.keys()==inventory.keys() and len(results)==summary['activeCells'],
            'Bulk scorecard and registry cell populations differ')
    return summary,results


def base_inventory(path):
    with closing(connect_readonly(path)) as db:
        integrity(db)
        require(db.execute('SELECT count(*) FROM snapshot').fetchone()[0]==1,
                'Expected one exact draft snapshot')
        (head,tree)=db.execute('SELECT commit_id,tree_id FROM snapshot').fetchone()
        evidence=db.execute('SELECT ledger_sha256,authority,clause_count FROM evidence').fetchall()
        require(len(evidence)==1 and tuple(evidence[0])[1:]==('PRODUCER_DRAFT',len(CLAUSES)),
                'Expected the native producer draft registry')
        require(not db.execute("SELECT 1 FROM sqlite_schema WHERE name='bulk_checkpoint'").fetchone(),
                'Bulk work requires its original sealed registry as input')
        inventory={row[0]:tuple(row)[1:] for row in db.execute(
            'SELECT id,path,oid,mode,subsystem,category FROM cells ORDER BY id')}
        packet_rows={(r[0],r[1]):r[2] for r in db.execute(
            'SELECT cell,clause,disposition FROM producer_assessments')}
        require(all(cell in inventory and clause in CLAUSES for cell,clause in packet_rows),
                'Producer packet references an unknown obligation')
    return head,tree,evidence[0][0],inventory,packet_rows


def integrity(db):
    require([tuple(row) for row in db.execute('PRAGMA quick_check')]==[('ok',)]
            and not db.execute('PRAGMA foreign_key_check').fetchone(),
            'Bulk registry integrity or reference check failed')


def initialize(output, baseline, binding):
    if output.exists():
        return
    with TemporaryDirectory(prefix='dex-bulk-registry-',dir=output.parent) as scratch:
        staged=Path(scratch)/'registry.sqlite3'
        staged.write_bytes(baseline)
        with closing(sqlite3.connect(staged)) as db, db:
            db.executescript(EXTENSION)
            db.execute('INSERT INTO bulk_checkpoint VALUES(1,?,?,0)',(binding,''))
            db.executemany('INSERT INTO bulk_clause_policy VALUES(?,?)',sorted(NEXT_EVIDENCE.items()))
        try:
            os.link(staged,output)
        except FileExistsError:
            # Another invocation initialized the same output. Validate its pins before participating.
            pass


def records(cells, profiles, packet_rows):
    for cell in cells:
        for clause,status,measured,digest,body in profiles[cell]:
            if packet_rows.get((cell,clause), 'UNRESOLVED')=='UNRESOLVED':
                yield cell,clause,status,measured,digest,body


def verify_resume(db, binding, profiles, packet_rows):
    integrity(db)
    expected_schema={statement.strip() for statement in EXTENSION.split(';') if statement.strip()}
    actual_schema={row[0].strip() for row in db.execute(
        "SELECT sql FROM sqlite_schema WHERE sql IS NOT NULL AND (name GLOB 'bulk_*' OR name='assessment_obligations')")}
    whole_schema={row[0].strip() for row in db.execute('SELECT sql FROM sqlite_schema WHERE sql IS NOT NULL')}
    sealed_schema={row[0].strip() for row in db.execute('SELECT sql FROM sealed.sqlite_schema WHERE sql IS NOT NULL')}
    require(actual_schema==expected_schema and whole_schema==expected_schema|sealed_schema,
            'Bulk working schema differs from its evaluator or sealed registry')
    checkpoint=db.execute('SELECT binding,last_cell,processed_cells FROM bulk_checkpoint').fetchall()
    require(len(checkpoint)==1 and checkpoint[0][0]==binding,
            'Bulk resume pins or evaluator differ; choose a new output')
    _,cursor,processed=checkpoint[0]
    prefix=[cell for cell in profiles if cell<=cursor]
    require(len(prefix)==processed and ((not cursor and not processed) or cursor in profiles),
            'Bulk cursor differs from its stable cell population')
    require(dict(db.execute('SELECT clause,next_evidence FROM bulk_clause_policy'))==NEXT_EVIDENCE,
            'Bulk clause policy was changed')
    for table in BASE_TABLES:
        # Known table names from the native schema. The attached registry is read-only.
        for owner,other in (('main','sealed'),('sealed','main')):
            extra=db.execute(f'SELECT * FROM {owner}.{table} EXCEPT SELECT * FROM {other}.{table} LIMIT 1').fetchone()
            require(extra is None,'Bulk working copy differs from sealed '+table)
    actual=db.execute('''SELECT e.cell,e.clause,e.status,e.measured_units,e.witness_sha256,w.body
                           FROM bulk_clause_evidence e JOIN bulk_witnesses w ON w.digest=e.witness_sha256
                          ORDER BY e.cell,e.clause''')
    require(list(actual)==list(records(sorted(prefix),profiles,packet_rows)),
            'Stored bulk evidence differs from pinned scorecard replay')
    require(not db.execute('''SELECT 1 FROM bulk_witnesses w
                          WHERE NOT EXISTS (SELECT 1 FROM bulk_clause_evidence e WHERE e.witness_sha256=w.digest) LIMIT 1''').fetchone(),
            'Bulk evidence contains an unbound witness')


def advance(db, profiles, packet_rows, batch_size):
    with db:
        db.execute('BEGIN IMMEDIATE')
        cursor,processed=db.execute('SELECT last_cell,processed_cells FROM bulk_checkpoint').fetchone()
        cells=[row[0] for row in db.execute('SELECT id FROM cells WHERE id>? ORDER BY id LIMIT ?',
                                           (cursor,batch_size))]
        if not cells:
            return 0,0
        rows=list(records(cells,profiles,packet_rows))
        db.executemany('INSERT INTO bulk_witnesses VALUES(?,?) ON CONFLICT(digest) DO NOTHING',
                       [(row[4],row[5]) for row in rows])
        db.executemany('INSERT INTO bulk_clause_evidence VALUES(?,?,?,?,?)',[row[:5] for row in rows])
        db.execute('UPDATE bulk_checkpoint SET last_cell=?,processed_cells=? WHERE singleton=1',
                   (cells[-1],processed+len(cells)))
    return len(cells),sum(row[3] for row in rows)


def method_coverage(db):
    """Count unique clauses per method, independently of witness deduplication."""
    methods=defaultdict(lambda:defaultdict(Counter))
    for clause,raw,cells in db.execute('''
            SELECT e.clause,w.body,count(*) FROM bulk_clause_evidence e
            JOIN bulk_witnesses w ON w.digest=e.witness_sha256
            GROUP BY e.clause,w.digest ORDER BY e.clause,w.digest'''):
        proof=load_json(raw)
        if 'independentReviewReference' in proof:
            methods[clause]['reference:bounded-independent-scope']['obligations']+=cells
        for method,counts in proof['populations'].items():
            stats=methods[clause]['population:'+method]
            stats['obligations']+=cells
            stats['measuredUnits']+=cells*(counts['beneficial']+counts['adverse'])
            stats['unknownUnits']+=cells*counts['unknown']
        for method,count in Counter(item['method'] for item in proof['candidates']).items():
            stats=methods[clause]['candidate:'+method]
            stats['obligations']+=cells
            stats['candidateSightings']+=count*cells
    return {clause:dict(coverage) for clause,coverage in methods.items()}


def summarize(db, binding, new_cells, new_units, elapsed):
    clauses={}
    for clause,bulk_status,producer_status,count,units in db.execute('''
        SELECT clause,bulk_status,producer_status,count(*),sum(measured_units)
          FROM assessment_obligations GROUP BY clause,bulk_status,producer_status ORDER BY clause,bulk_status'''):
        row=clauses.setdefault(clause,dict(bulk=Counter(),producer=Counter(),measuredUnits=0))
        row['bulk'][bulk_status]+=count
        row['producer'][producer_status]+=count
        row['measuredUnits']+=units
    cursor,processed=db.execute('SELECT last_cell,processed_cells FROM bulk_checkpoint').fetchone()
    cells=db.execute('SELECT count(*) FROM cells').fetchone()[0]
    require(sum(sum(row['producer'].values()) for row in clauses.values())==cells*len(CLAUSES),
            'Bulk obligation census differs from the registry')
    witnesses,bytes_used=db.execute('SELECT count(*),COALESCE(sum(length(body)),0) FROM bulk_witnesses').fetchone()
    return dict(schema=SCHEMA,**binding,activeCells=cells,obligations=cells*len(CLAUSES),
        processedCells=processed,lastCell=cursor,complete=processed==cells,clauses=clauses,
        methodCoverage=method_coverage(db),
        witnessObjects=witnesses,witnessBytes=bytes_used,wholeClauseDecisionsAdded=0,
        run=dict(cellsProcessed=new_cells,measuredUnitsRecorded=new_units,elapsedSeconds=round(elapsed,6),
                 measuredUnitsPerSecond=round(new_units/max(elapsed,1e-9),2)))


def apply(repo, ref, baseline_path, baseline_pin, scorecard, scorecard_pin, output, *, batch_size=256, max_batches=None):
    started=perf_counter()
    require(1<=batch_size<=1024 and (max_batches is None or max_batches>0),'Invalid bulk batch limit')
    output=external(output,repo)
    baseline_path=baseline_path.resolve()
    require(output.parent.is_dir() and output!=baseline_path and
            (not output.exists() or not output.samefile(baseline_path)),
            'Bulk output must be a separate working copy outside the checkout')
    raw=pinned(baseline_path,baseline_pin,MAX_REGISTRY_BYTES)
    head,tree,ledger,inventory,packet_rows=base_inventory(baseline_path)
    exact,exact_tree,entries=snapshot(repo,ref)
    require((head,tree)==(exact,exact_tree) and {row[:3] for row in inventory.values()}==
            {(entry.path,entry.oid,entry.mode) for entry in entries},
            'Bulk registry cells differ from their exact Git objects')
    summary,profiles=scorecard_profiles(repo,exact,entries,scorecard,scorecard_pin,inventory)
    require((head,tree,ledger)==
            (summary['commit'],summary['tree'],summary['ledgerSha256']),
            'Bulk registry, scorecard and Git snapshot differ')
    pinned(baseline_path,baseline_pin,MAX_REGISTRY_BYTES)
    owner=Path(__file__).resolve().parent
    evaluators={name:sha((owner/name).read_bytes().replace(b'\r\n',b'\n')) for name in
                ('bulk_assessment.py','bulk_methods.py','advisory_health.py','cell_review.py','documentation_observations.py',
                 'cohort_packet.py','qualification_evidence.py','role_obligations.py','snapshot.py')}
    binding=dict(commit=head,tree=tree,ledgerSha256=ledger,sourceRegistrySha256=baseline_pin,
                 scorecardSha256=scorecard_pin,evaluators=evaluators)
    encoded=canonical(binding)
    initialize(output,raw,encoded)
    visited=units=batches=0
    with closing(sqlite3.connect(output.as_uri()+'?mode=rw',uri=True,timeout=30)) as db:
        db.execute('PRAGMA foreign_keys=ON')
        db.execute('PRAGMA synchronous=FULL')
        db.execute('ATTACH DATABASE ? AS sealed',(baseline_path.as_uri()+'?mode=ro',))
        with db:
            db.execute('BEGIN')
            verify_resume(db,encoded,profiles,packet_rows)
        while max_batches is None or batches<max_batches:
            count,measured=advance(db,profiles,packet_rows,batch_size)
            if not count:
                break
            visited+=count
            units+=measured
            batches+=1
        with db:
            db.execute('BEGIN')
            report=summarize(db,binding,visited,units,perf_counter()-started)
            advisory=summary['advisory']
            historical = advisory.get('nativeQualification',{}).get('historicalReports', [])
            if historical:
                report['historicalQualificationReferences'] = historical
            return dict(report,inputEvidence=dict(
                runtimeReceipts=len(advisory.get('runtimeReceiptDigests',())),
                qualificationReports=len(advisory.get('nativeQualification',{}).get('reports',())),
                producerPacketObligations=len(packet_rows),historicalEvidenceImported=False))
