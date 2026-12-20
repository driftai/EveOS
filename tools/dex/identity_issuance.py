"""Transactional external identity registration core; no CLI or custody initializer."""
from base64 import b64encode
from contextlib import closing
import json
from pathlib import Path
import sqlite3
from uuid import UUID

from admission_registry import key_identity
from cell_review import HEX, canonical, read_bounded, require, sha, unique_fields
from cohort_packet import external
from scorecard import exact_ledger
from snapshot import commit_coordinates
from identity_readiness_preview import preview

_ROLES = ('producer', 'reviewer', 'custodian')
_REASONS = {'GENERATED', 'HASH_BOUND', 'LINE_SENSITIVE', 'ENCODING_UNPROVEN', 'INLINE_UNPROVEN'}
_MAX = 64


def _verify_approval(plan_raw, signatures, allowed, principals):
    """All roles must sign identical bytes in issuance-only namespaces."""
    import subprocess
    from tempfile import TemporaryDirectory
    require(signatures.keys() == principals.keys() == set(_ROLES) and
            len(set(principals.values())) == len(_ROLES),
            'Separate issuance producer, reviewer and custodian required')
    keys = {key_identity(signature) for signature in signatures.values()}
    require(len(keys) == len(_ROLES), 'Issuance requires distinct direct signing keys')
    with TemporaryDirectory(prefix='dex-issuance-verify-') as folder:
        stage = Path(folder)
        trusted = stage/'allowed_signers'
        trusted.write_bytes(allowed)
        for role in _ROLES:
            sig = stage/(role+'.sig')
            sig.write_bytes(signatures[role])
            result = subprocess.run(['ssh-keygen','-Y','verify','-f',str(trusted),
                '-I',principals[role],'-n','eveos-dex-identity-issuance-'+role+'-v1','-s',str(sig)],
                input=plan_raw, capture_output=True, timeout=15, check=False)
            require(result.returncode == 0, 'Invalid detached issuance approval: '+role)


def register_external(repo, registry, anchor_path, anchor_pin, allowed_path,
                      plan_path, plan_pin, ledger_path, sidecar_path, signatures):
    """Consume an independently provisioned custody database, never create one."""
    repo, registry = repo.resolve(), registry.absolute()
    require(registry.is_file() and registry.resolve() == registry,
            'Existing canonical issuance custody database required')
    external(registry, repo)
    anchor_raw = read_bounded(anchor_path.absolute())
    require(sha(anchor_raw) == anchor_pin, 'Issuance custody anchor pin differs')
    anchor = json.loads(anchor_raw, object_pairs_hook=unique_fields)
    allowed = read_bounded(allowed_path.absolute())
    require(anchor.get('schema') == 'eveos.dex.issuance-custody-anchor.v1' and
            anchor.get('registryPath') == str(registry) and
            anchor.get('allowedSignersSha256') == sha(allowed),
            'Issuance-specific operator trust required')
    raw = read_bounded(plan_path.absolute())
    require(sha(raw) == plan_pin, 'Approved plan pin differs')
    plan = json.loads(raw, object_pairs_hook=unique_fields)
    require(set(plan) == {'schema','anchorSha256','ledgerSha256','sidecarSha256','commit','tree','expectedHead','rows'} and
            plan['schema'] == 'eveos.dex.external-identity-plan.v1' and
            plan['anchorSha256'] == anchor_pin and
            (plan['expectedHead'] == 'EMPTY' or HEX.fullmatch(plan['expectedHead'])),
            'Invalid issuance plan or expected head')
    ledger, _, digest = exact_ledger(repo, plan['commit'], ledger_path.resolve())
    require((plan['commit'],plan['tree'],plan['ledgerSha256']) ==
            (ledger['commit'],ledger['tree'],digest), 'Approved plan source no longer matches ledger')
    active = {r['path']:r for r in ledger['records'] if r['state']=='active'}
    require(len({r['id'] for r in ledger['records']}) == len(ledger['records']), 'Duplicate draft identity')
    rows = plan['rows']
    require(isinstance(rows,list) and 1 <= len(rows) <= _MAX and
            len({r['path'] for r in rows}) == len(rows), 'Invalid bounded issuance population')
    for row in rows:
        require(set(row) == {'path','id','oid','mode','reason','justification','ancestryAcknowledgment'} and
                row['reason'] in _REASONS and isinstance(row['justification'],str) and
                1 <= len(row['justification'].strip()) <= 512 and
                row['mode'] in ('100644','100755') and str(UUID(row['id'])) == row['id'] and
                all(active.get(row['path'],{}).get(k) == row[k] for k in ('id','oid','mode')),
                'External registration differs from exact active draft or lacks justification')
    continuity = preview(repo,plan['commit'],ledger_path,digest,sidecar_path,
                         plan['sidecarSha256'],[r['path'] for r in rows])
    ancestry = {item['path']:item['ancestry'] for item in continuity['items']}
    require(all(r['ancestryAcknowledgment'] == ancestry[r['path']] for r in rows),
            'Signed ancestry acknowledgment differs from accepted draft; no inference permitted')
    signed = {r:read_bounded(p.absolute()) for r,p in signatures.items()}
    _verify_approval(raw,signed,allowed,anchor['principals'])
    def encoded(data):
        return b64encode(data).decode('ascii')
    evidence = dict(plan=encoded(raw), signatures={role:encoded(sig) for role,sig in signed.items()},
                    allowedSigners=encoded(allowed), allowedSignersSha256=sha(allowed), anchorSha256=anchor_pin)
    receipt = dict(schema='eveos.dex.external-identity-receipt.v1', planSha256=plan_pin,
                   predecessor=plan['expectedHead'], commit=plan['commit'], tree=plan['tree'],
                   registered=len(rows), placement='EXTERNAL_ONLY',
                   unknownAncestry=sum(a=='UNKNOWN' for a in ancestry.values()),
                   approvalEvidenceSha256=sha(canonical(evidence)))
    receipt_raw = canonical(dict(receipt=receipt, approvalEvidence=evidence))
    head = sha(receipt_raw)
    with closing(sqlite3.connect(registry.as_uri()+'?mode=rw', uri=True)) as db, db:
        db.execute('PRAGMA foreign_keys=ON')
        db.execute('PRAGMA synchronous=FULL')
        db.execute('BEGIN IMMEDIATE')
        require(commit_coordinates(repo,'HEAD') == (plan['commit'],plan['tree']),
                'Checkout no longer at approved source')
        state = db.execute('SELECT anchor,head FROM custody WHERE singleton=1').fetchone()
        require(state is not None and state[0] == anchor_raw, 'Custody is not provisioned for this anchor')
        existing = db.execute('SELECT body FROM issuance_receipts WHERE digest=?',(head,)).fetchone()
        if state[1] == head:
            require(existing == (receipt_raw,), 'Corrupt committed issuance receipt')
            actual = db.execute('SELECT id,path,oid,mode FROM issued_identities WHERE receipt=? ORDER BY path',(head,)).fetchall()
            require(actual == sorted([(r['id'],r['path'],r['oid'],r['mode']) for r in rows],
                                    key=lambda row: row[1]), 'Corrupt committed issuance population')
            return dict(receipt, head=head, replay=True)
        require(state[1] == plan['expectedHead'] and existing is None,
                'Custody head differs from exact approved predecessor')
        for r in rows:
            require(db.execute('SELECT 1 FROM issued_identities WHERE id=? OR path=?',
                               (r['id'],r['path'])).fetchone() is None,
                    'Custody already records this identity or path')
        db.execute('INSERT INTO issuance_receipts(digest,body) VALUES (?,?)',(head,receipt_raw))
        db.executemany('INSERT INTO issued_identities(id,path,oid,mode,receipt) VALUES (?,?,?,?,?)',
                       [(r['id'],r['path'],r['oid'],r['mode'],head) for r in rows])
        require(commit_coordinates(repo,'HEAD') == (plan['commit'],plan['tree']),
                'Checkout moved before custody commit')
        db.execute('UPDATE custody SET head=? WHERE singleton=1',(head,))
    return dict(receipt, head=head, replay=False)

def inline_postimage(source, path, draft_id, reviewed_sha256, *, maximum_lines):
    """Pure pre/postimage operation for an exact, independently approved Python class.

    Caller must establish that this exact source is standalone and no consumer
    binds its bytes, line positions, or header. This is not an approval oracle.
    """
    import ast
    from identity import markers

    require(type(maximum_lines) is int and 1 <= maximum_lines <= 440 and
            path.endswith('.py') and sha(source) == reviewed_sha256 and
            0 < len(source) <= 64*1024 and b'\r' not in source and source.endswith(b'\n'),
            'Source outside exact LF Python header-placement scope')
    text = source.decode('ascii')
    lines = text.splitlines()
    require(len(lines) < maximum_lines and not text.startswith('#!') and
            not any('coding' in line for line in lines[:2]) and not list(markers(path, lines)),
            'Python prologue, line cap, or existing marker requires external placement')
    parsed = UUID(draft_id)
    require(str(parsed) == draft_id and parsed.version in (4,5), 'Invalid approved draft identity')
    before = ast.parse(text)
    require(before.body and before.body[0].lineno == 1 and
            all(isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef)) for node in before.body),
            'Source is not a standalone definition module')
    inserted = f'# @dex-id: {draft_id}\n'.encode('ascii')
    result = inserted + source
    after = ast.parse(result.decode('ascii'))
    hits = list(markers(path, result.decode('ascii').splitlines()))
    require(ast.dump(before) == ast.dump(after) and len(hits) == 1 and
            hits[0][2] == draft_id and result[len(inserted):] == source,
            'Inline semantics or exact recovery check differs')
    return result, dict(preimageSha256=sha(source), postimageSha256=sha(result),
                        recoveryPrefixBytes=len(inserted), linesShifted=1, applied=False)
