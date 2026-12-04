"""Persist exact cohort admissions after verification of three externally authorized keys."""
import base64
from contextlib import closing
import sqlite3
import struct
import subprocess
from tempfile import TemporaryDirectory
from pathlib import Path

from cell_review import ARTIFACT_NAME, HEX, canonical, read_bounded, require, sha, unique_fields
from cohort_packet import external
import json

NAMESPACES = {
    'producer':'eveos-dex-packet-v1',
    'reviewer':'eveos-dex-review-v1',
    'admitter':'eveos-dex-admission-v1',
}
SSHSIG_HEADER = b'-----BEGIN SSH SIGNATURE-----'
SSHSIG_FOOTER = b'-----END SSH SIGNATURE-----'
ED25519 = b'\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20'
REGISTRY_VERSION = 1


def key_identity(signature):
    lines = signature.splitlines()
    require(len(lines)>=3 and lines[0]==SSHSIG_HEADER and lines[-1]==SSHSIG_FOOTER,
            'Expected a detached OpenSSH signature')
    wire = base64.b64decode(b''.join(lines[1:-1]),validate=True)
    require(len(wire)>14 and wire.startswith(b'SSHSIG\x00\x00\x00\x01'),'Unsupported OpenSSH signature wire format')
    size = struct.unpack_from('>I',wire,10)[0]
    key = wire[14:14+size]
    require(size==len(ED25519)+32 and len(key)==size and key.startswith(ED25519),
            'Admission registry requires distinct direct Ed25519 signing keys')
    return sha(key)


def verify_signatures(result, contents, signer_list, signer_sha256, signatures, *, retained=None):
    allowed = read_bounded(signer_list.absolute())
    payloads = {role:read_bounded(path.absolute()) for role,path in signatures.items()}
    return verify_signature_bytes(result,contents,allowed,signer_sha256,payloads,retained=retained)


def verify_signature_bytes(result, contents, allowed, signer_sha256, signatures, *, retained=None):
    require(sha(allowed)==signer_sha256,'Authorized signer source digest mismatch')
    pins = dict(producer='packetSha256',reviewer='reviewSha256',admitter='authoritySha256')
    require(contents.keys()==signatures.keys()==NAMESPACES.keys()
            and all(sha(contents[role])==result[pins[role]] for role in NAMESPACES),
            'Signature inputs differ from the recomputed admission')
    verified = {}
    with TemporaryDirectory(prefix='dex-signature-check-') as folder:
        stage = Path(folder)
        trusted = stage/'allowed_signers'
        trusted.write_bytes(allowed)
        for role,namespace in NAMESPACES.items():
            signature = signatures[role]
            key = key_identity(signature)
            path = stage/(role+'.sig')
            path.write_bytes(signature)
            principal = result[role]
            run = subprocess.run(['ssh-keygen','-Y','verify','-f',str(trusted),'-I',principal,
                                  '-n',namespace,'-s',str(path)],input=contents[role],
                                 capture_output=True,timeout=15,check=False)
            require(run.returncode==0,'Detached signature was not authorized for role: '+role)
            verified[role] = dict(principal=principal,keySha256=key,signatureSha256=sha(signature))
            if retained is not None:
                retained[role+'.json'] = contents[role]
                retained[role+'.sig'] = signature
    require(len({row['keySha256'] for row in verified.values()})==3,
            'Producer, reviewer and admission authority must use distinct signing keys')
    if retained is not None:
        retained['allowed_signers'] = allowed
    return dict(allowedSignersSha256=signer_sha256,signatures=verified)


def pinned_registry(path, anchor_file, digest, signer_digest):
    raw=read_bounded(anchor_file.absolute())
    require(sha(raw)==digest,'Operator registry anchor digest mismatch')
    anchor=json.loads(raw,object_pairs_hook=unique_fields)
    require(anchor.get('schema')=='eveos.dex.registry-anchor.v1'
            and ARTIFACT_NAME.fullmatch(anchor.get('registryId',''))
            and Path(anchor['registryPath'])==path
            and anchor.get('allowedSignersSha256')==signer_digest,'Registry path or signer policy differs from operator anchor')
    return raw


def anchor_state(db, anchor, expected, receipt):
    require(expected=='EMPTY' or isinstance(expected,str) and HEX.fullmatch(expected),
            'An external expected registry head is required')
    db.execute('CREATE TABLE IF NOT EXISTS trust (singleton INTEGER PRIMARY KEY CHECK(singleton=1), anchor BLOB, head TEXT)')
    db.execute('CREATE TABLE IF NOT EXISTS ancestry (receipt TEXT PRIMARY KEY REFERENCES admissions(digest), predecessor TEXT)')
    current=db.execute('SELECT anchor,head FROM trust WHERE singleton=1').fetchone()
    if current is None:
        require(expected=='EMPTY' and db.execute('SELECT count(*) FROM admissions').fetchone()[0]==0,
                'Registry is missing, rolled back or unanchored')
        db.execute('INSERT INTO trust(singleton,anchor,head) VALUES(1,?,?)',(anchor,'EMPTY'))
        return 'EMPTY'
    require(current[0]==anchor,'Registry trust identity differs from the external anchor')
    prev=db.execute('SELECT predecessor FROM ancestry WHERE receipt=?',(receipt,)).fetchone()
    require(current[1]==expected or current[1]==receipt and prev==(expected,),
            'Registry head differs from the externally expected head')
    return current[1]


def persist(path, result, verification, *, anchor=None, expected_head=None, retained=None):
    require(path.is_absolute() and path.resolve()==path,'Admission registry must use its canonical path')
    record = registry_record(result,verification,anchor,retained)
    receipt = sha(record)
    with closing(sqlite3.connect(path,timeout=15,isolation_level=None)) as db:
        db.execute('PRAGMA foreign_keys=ON')
        db.execute('PRAGMA synchronous=FULL')
        db.execute('BEGIN IMMEDIATE')
        try:
            version = db.execute('PRAGMA user_version').fetchone()[0]
            if version==0:
                require(db.execute('SELECT count(*) FROM sqlite_master').fetchone()[0]==0,
                        'Unrecognized existing admission registry')
                db.execute('CREATE TABLE admissions(digest TEXT PRIMARY KEY, body BLOB NOT NULL)')
                db.execute('''CREATE TABLE cells(cell TEXT NOT NULL, snapshot TEXT NOT NULL, revision TEXT NOT NULL,
                            receipt TEXT NOT NULL REFERENCES admissions(digest), PRIMARY KEY(cell,snapshot))''')
                db.execute(f'PRAGMA user_version={REGISTRY_VERSION}')
            else:
                require(version==REGISTRY_VERSION,'Unsupported admission registry schema')
            head=anchor_state(db,anchor,expected_head,receipt) if anchor is not None else None
            if anchor is not None:
                db.execute('''CREATE TABLE IF NOT EXISTS signed_artifacts (
                           receipt TEXT REFERENCES admissions(digest), name TEXT NOT NULL, body BLOB NOT NULL,
                           PRIMARY KEY(receipt,name))''')
            existing = db.execute('SELECT body FROM admissions WHERE digest=?',(receipt,)).fetchone()
            cells = [(row['id'],result['commit'],row['revision'],receipt) for row in result['cells']]
            if existing is None:
                db.execute('INSERT INTO admissions(digest,body) VALUES (?,?)',(receipt,record))
                for row in cells:
                    conflict = db.execute('SELECT receipt FROM cells WHERE cell=? AND snapshot=?',row[:2]).fetchone()
                    require(conflict is None,'A different receipt already covers this cell and snapshot')
                    db.execute('INSERT INTO cells(cell,snapshot,revision,receipt) VALUES (?,?,?,?)',row)
                if anchor is not None:
                    db.execute('INSERT INTO ancestry(receipt,predecessor) VALUES (?,?)',(receipt,head))
                    db.execute('UPDATE trust SET head=? WHERE singleton=1',(receipt,))
                    db.executemany('INSERT INTO signed_artifacts(receipt,name,body) VALUES (?,?,?)',
                                   [(receipt,name,data) for name,data in retained.items()])
            else:
                stored = db.execute('SELECT cell,snapshot,revision,receipt FROM cells WHERE receipt=?',(receipt,)).fetchall()
                require(existing==(record,) and sorted(stored)==sorted(cells),'Stored admission replay differs')
                if anchor is not None:
                    evidence=dict(db.execute('SELECT name,body FROM signed_artifacts WHERE receipt=?',(receipt,)))
                    require(evidence==retained,'Retained signed evidence differs')
            db.commit()
        except BaseException:
            db.rollback()
            raise
    return dict(registryReceiptSha256=receipt,registeredCells=len(cells),authorityVerification=verification)


def registry_record(result, verification, anchor, retained):
    wrapper=dict(admission=result,authorityVerification=verification)
    if anchor is not None:
        require(retained and len(retained)==7,'Anchored admission requires the exact signed artifacts')
        wrapper.update(registryAnchorSha256=sha(anchor),artifactHashes={name:sha(data) for name,data in retained.items()})
    return canonical(wrapper)


def verify_registration(result, exported, trust):
    """Read and verify signed admission evidence at a separately pinned registry head."""
    path,anchor_file,anchor_pin,signer_list,signer_pin,expected_head = trust
    require(path.is_absolute() and path.resolve()==path and path.is_file()
            and isinstance(expected_head,str) and HEX.fullmatch(expected_head),
            'A canonical admission registry and its externally pinned head are required')
    anchor=pinned_registry(path,anchor_file,anchor_pin,signer_pin)
    digest=exported.get('registryReceiptSha256')
    require(isinstance(digest,str) and HEX.fullmatch(digest),'A signed registry export is required')
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as db:
        db.execute('BEGIN')
        require(db.execute('PRAGMA user_version').fetchone()==(REGISTRY_VERSION,)
                and db.execute("SELECT count(*) FROM sqlite_master WHERE type='table' AND name='trust'").fetchone()==(1,),
                'An anchored admission registry is required')
        require(db.execute('SELECT anchor,head FROM trust WHERE singleton=1').fetchone()==(anchor,expected_head),
                'Admission registry anchor or externally pinned head differs')
        ancestry=db.execute('''WITH RECURSIVE chain(receipt) AS (
                SELECT ? UNION SELECT ancestry.predecessor FROM ancestry JOIN chain USING (receipt))
            SELECT EXISTS(SELECT 1 FROM chain WHERE receipt='EMPTY'),
                   EXISTS(SELECT 1 FROM chain WHERE receipt=?)''',(expected_head,digest)).fetchone()
        require(ancestry==(1,1),'Admission is outside the pinned registry history')
        stored=db.execute('SELECT body FROM admissions WHERE digest=?',(digest,)).fetchone()
        retained=dict(db.execute('SELECT name,body FROM signed_artifacts WHERE receipt=?',(digest,)))
        cells=db.execute('SELECT cell,snapshot,revision,receipt FROM cells WHERE receipt=?',(digest,)).fetchall()
    allowed=read_bounded(signer_list.absolute())
    names={'allowed_signers',*(role+suffix for role in NAMESPACES for suffix in ('.json','.sig'))}
    require(retained.keys()==names and retained['allowed_signers']==allowed,
            'Registry signed artifacts or allowed signers differ')
    contents={role:retained[role+'.json'] for role in NAMESPACES}
    signatures={role:retained[role+'.sig'] for role in NAMESPACES}
    proof=verify_signature_bytes(result,contents,allowed,signer_pin,signatures)
    record=registry_record(result,proof,anchor,retained)
    expected_cells=sorted((row['id'],result['commit'],row['revision'],digest) for row in result['cells'])
    require(sha(record)==digest and stored==(record,) and sorted(cells)==expected_cells
            and exported==dict(result,registryReceiptSha256=digest,registeredCells=len(cells),authorityVerification=proof),
            'Signed admission export differs from the verified registry record')


def register(args, result):
    from cohort_admission import write_result
    contents = {
        'producer':read_bounded(args.packet.absolute()/'packet.json'),
        'reviewer':read_bounded(args.review_evidence.absolute()/'review.json'),
        'admitter':read_bounded(args.authority.absolute()),
    }
    signatures = {role:getattr(args,role+'_signature') for role in NAMESPACES}
    registry = external(args.registry,args.repo)
    target = external(args.out,args.repo)
    require(target!=registry,'Registry and export must have distinct paths')
    retained = {}
    anchor=pinned_registry(registry,args.registry_anchor,args.registry_anchor_sha256,args.allowed_signers_sha256)
    verified=verify_signatures(result,contents,args.allowed_signers,args.allowed_signers_sha256,signatures,retained=retained)
    output=canonical(dict(result,**persist(registry,result,verified,anchor=anchor,
                                         expected_head=args.expected_registry_head,retained=retained)))
    write_result(target,output)
    return sha(output)
