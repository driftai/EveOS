"""Signed identity registration for existing custody; never provisions custody."""
from base64 import b64encode
from contextlib import closing
from hashlib import new as digest_for_format
import json
import os
from stat import S_IMODE, S_ISREG
from tempfile import NamedTemporaryFile
from pathlib import Path
import sqlite3
from uuid import UUID

from admission_registry import key_identity
from cell_review import HEX, canonical, read_bounded, require, sha, unique_fields
from cohort_packet import external
from scorecard import exact_ledger
from snapshot import commit_coordinates, git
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


def register_external(*args):
    return _register(*args, inline=False)


def register_inline(*args):
    return _register(*args, inline=True)


def _register(repo, registry, anchor_path, anchor_pin, allowed_path,
                      plan_path, plan_pin, ledger_path, sidecar_path, signatures, *, inline):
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
    extra = {'checkoutPath'} if inline else set()
    schema = 'eveos.dex.inline-identity-plan.v1' if inline else 'eveos.dex.external-identity-plan.v1'
    require(set(plan) == {'schema','anchorSha256','ledgerSha256','sidecarSha256','commit','tree','expectedHead','rows'} | extra and
            plan['schema'] == schema and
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
    if inline:
        require(len(rows)==1 and plan['checkoutPath']==anchor.get('inlineCheckoutPath')==str(repo) and
                not git(repo,'branch','--show-current').strip(),
                'Inline placement requires the exact detached, exclusively owned checkout')
    placement_fields = {'preimageSha256','postimageSha256','maximumLines'} if inline else set()
    for row in rows:
        require(set(row) == {'path','id','oid','mode','reason','justification','ancestryAcknowledgment'} | placement_fields and
                row['reason'] in ({'INLINE_STANDALONE_REVIEWED'} if inline else _REASONS) and isinstance(row['justification'],str) and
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
    if inline:
        row, = rows
        require(row['mode']=='100644' and row['ancestryAcknowledgment']!='UNKNOWN',
                'Unknown ancestry or nonstandard mode requires external placement')
        require(int(git(repo,'cat-file','-s',row['oid'])) <= 64*1024,
                'Oversized source requires external placement')
        require(not git(repo,'diff','--cached','--name-only','-z','--',':(literal)'+row['path']),
                'Staged target changes require a separate approved source')
        source = git(repo,'cat-file','blob',row['oid'])
        post, _ = inline_postimage(source,row['path'],row['id'],row['preimageSha256'],
                                   maximum_lines=row['maximumLines'])
        require(sha(post) == row['postimageSha256'], 'Approved postimage differs')
        target = repo/row['path']
        require(target.resolve()==target and target.is_relative_to(repo),
                'Inline source path redirected')
    def encoded(data):
        return b64encode(data).decode('ascii')
    evidence = dict(plan=encoded(raw), signatures={role:encoded(sig) for role,sig in signed.items()},
                    allowedSigners=encoded(allowed), allowedSignersSha256=sha(allowed), anchorSha256=anchor_pin)
    receipt = dict(schema='eveos.dex.inline-identity-receipt.v1' if inline else 'eveos.dex.external-identity-receipt.v1', planSha256=plan_pin,
                   predecessor=plan['expectedHead'], commit=plan['commit'], tree=plan['tree'],
                   registered=len(rows), placement='INLINE' if inline else 'EXTERNAL_ONLY',
                   unknownAncestry=sum(a=='UNKNOWN' for a in ancestry.values()),
                   approvalEvidenceSha256=sha(canonical(evidence)))
    if inline:
        object_format = git(repo,'rev-parse','--show-object-format').decode('ascii').strip()
        require(object_format in ('sha1','sha256'), 'Unsupported Git object format')
        post_object = digest_for_format(object_format, b'blob '+str(len(post)).encode('ascii')+b'\0'+post).hexdigest()
        receipt.update(preimageSha256=row['preimageSha256'],postimageSha256=row['postimageSha256'],
                       postimageGitBlob=post_object, sourceState='WORKTREE_POSTIMAGE_NOT_COMMITTED')
    effective = [(r['id'],r['path'],post_object if inline else r['oid'],r['mode']) for r in rows]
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
        has_intent = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='inline_intent'").fetchone()
        if inline:
            require(has_intent, 'Provisioned inline recovery schema required')
        pending = db.execute('SELECT digest,body FROM inline_intent WHERE singleton=1').fetchone() if has_intent else None
        require(pending is None or (inline and pending == (head, receipt_raw)),
                'Another inline issuance is pending; recover it first')
        existing = db.execute('SELECT body FROM issuance_receipts WHERE digest=?',(head,)).fetchone()
        if state[1] == head:
            require(existing == (receipt_raw,), 'Corrupt committed issuance receipt')
            actual = db.execute('SELECT id,path,oid,mode FROM issued_identities WHERE receipt=? ORDER BY path',(head,)).fetchall()
            require(actual == sorted(effective,key=lambda row: row[1]), 'Corrupt committed issuance population')
            if inline:
                _apply_exact(target,source,post)
            return dict(receipt, head=head, replay=True)
        require(state[1] == plan['expectedHead'] and existing is None,
                'Custody head differs from exact approved predecessor')
        for r in rows:
            require(db.execute('SELECT 1 FROM issued_identities WHERE id=? OR path=?',
                               (r['id'],r['path'])).fetchone() is None,
                    'Custody already records this identity or path')
        if inline and pending is None:
            _source_state(target,source,post,allow_post=False)
            db.execute('INSERT INTO inline_intent(singleton,digest,body) VALUES (1,?,?)',(head,receipt_raw))
            db.commit()
            db.execute('BEGIN IMMEDIATE')
            require(db.execute('SELECT digest,body FROM inline_intent WHERE singleton=1').fetchone()==
                    (head,receipt_raw), 'Inline intent moved; retry exact approved plan')
        if inline:
            require(commit_coordinates(repo,'HEAD') == (plan['commit'],plan['tree']),
                    'Checkout moved before inline replacement')
            _apply_exact(target,source,post)
        db.execute('INSERT INTO issuance_receipts(digest,body) VALUES (?,?)',(head,receipt_raw))
        db.executemany('INSERT INTO issued_identities(id,path,oid,mode,receipt) VALUES (?,?,?,?,?)',
                       [(*row,head) for row in effective])
        require(commit_coordinates(repo,'HEAD') == (plan['commit'],plan['tree']),
                'Checkout moved before custody commit')
        db.execute('UPDATE custody SET head=? WHERE singleton=1',(head,))
        if inline:
            db.execute('DELETE FROM inline_intent WHERE singleton=1')
    return dict(receipt, head=head, replay=False)

def inline_postimage(source, path, draft_id, reviewed_sha256, *, maximum_lines):
    """Pure pre/postimage for an exact, independently approved standalone class.

    Caller must establish that this exact source is standalone and no consumer
    binds its bytes, line positions, or header. This is not an approval oracle.
    """
    import ast
    import re
    from classification import classify
    from identity import markers
    from snapshot import Entry

    require(classify(Entry(path,'100644','blob','',len(source)))[2]=='inline-candidate',
            'Generated, vendor and unsupported source require external placement')
    require(type(maximum_lines) is int and 1 <= maximum_lines <= 440 and
            path.endswith(('.py','.sh')) and sha(source) == reviewed_sha256 and
            0 < len(source) <= 64*1024 and b'\r' not in source and source.endswith(b'\n'),
            'Source outside exact LF header-placement scope')
    text = source.decode('ascii')
    lines = text.splitlines()
    require(len(lines) < maximum_lines and not text.startswith('#!') and
            not any('coding' in line for line in lines[:2]) and not list(markers(path, lines)),
            'Python prologue, line cap, or existing marker requires external placement')
    parsed = UUID(draft_id)
    require(str(parsed) == draft_id and parsed.version in (4,5), 'Invalid approved draft identity')
    def grammar(body):
        if path.endswith('.sh'):
            assignments = body.splitlines()
            require(all(re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*='[A-Za-z0-9 _.-]*'", line)
                        for line in assignments), 'Shell source exceeds literal assignment class')
            return assignments
        tree = ast.parse(body)
        require(tree.body and all(isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef))
                                  for node in tree.body), 'Python source is not a standalone definition module')
        return ast.dump(tree)
    before = grammar(text)
    inserted = f'# @dex-id: {draft_id}\n'.encode('ascii')
    result = inserted + source
    recovered = result[len(inserted):]
    after = (grammar(recovered.decode('ascii')) if path.endswith('.sh') else
             ast.dump(ast.parse(result.decode('ascii'))))
    hits = list(markers(path, result.decode('ascii').splitlines()))
    require(before == after and len(hits) == 1 and hits[0][2] == draft_id and recovered == source,
            'Inline grammar or exact recovery check differs')
    return result, dict(preimageSha256=sha(source), postimageSha256=sha(result),
                        recoveryPrefixBytes=len(inserted), linesShifted=1, applied=False)

def _source_state(target, source, post, *, allow_post=True):
    meta = target.lstat()
    require(target.resolve()==target and not target.is_symlink() and
            not getattr(meta,'st_file_attributes',0) & 0x400 and
            S_ISREG(meta.st_mode) and meta.st_nlink==1, 'Inline path not an ordinary exclusive file')
    with target.open('rb') as stream:
        current = stream.read(max(len(source),len(post))+1)
    require(current==source or (allow_post and current==post),
            'Inline worktree differs from both approved images')
    return current, S_IMODE(meta.st_mode)


def _apply_exact(target, source, post):
    current, mode = _source_state(target,source,post)
    if current==post:
        return
    temporary = None
    try:
        # Deterministic isolated scratch names are not used for trust. A killed
        # writer's orphan may be audited and removed separately in this checkout.
        with NamedTemporaryFile(dir=target.parent,prefix='.dex-inline-',delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(post)
            stream.flush()
            os.fsync(stream.fileno())
        temporary.chmod(mode)
        require(_source_state(target,source,post)[0]==source,
                'Inline source changed during replacement')
        if os.name=='nt':
            import ctypes
            move=ctypes.WinDLL('kernel32',use_last_error=True).MoveFileExW
            move.argtypes=(ctypes.c_wchar_p,ctypes.c_wchar_p,ctypes.c_uint)
            if not move(str(temporary),str(target),0x1 | 0x8):
                raise ctypes.WinError(ctypes.get_last_error())
        else:
            os.replace(temporary,target)
            directory=os.open(target.parent,os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        require(_source_state(target,source,post)[0]==post,
                'Inline source postimage readback differs')
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
