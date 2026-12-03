"""Persist exact cohort admissions after verification of three externally authorized keys."""
import base64
from contextlib import closing
import sqlite3
import struct
import subprocess
from tempfile import TemporaryDirectory
from pathlib import Path

from cell_review import canonical, read_bounded, require, sha
from cohort_packet import external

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


def verify_signatures(result, contents, signer_list, signer_sha256, signatures):
    allowed = read_bounded(signer_list.absolute())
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
            signature = read_bounded(signatures[role].absolute())
            key = key_identity(signature)
            path = stage/(role+'.sig')
            path.write_bytes(signature)
            principal = result[role]
            run = subprocess.run(['ssh-keygen','-Y','verify','-f',str(trusted),'-I',principal,
                                  '-n',namespace,'-s',str(path)],input=contents[role],
                                 capture_output=True,timeout=15,check=False)
            require(run.returncode==0,'Detached signature was not authorized for role: '+role)
            verified[role] = dict(principal=principal,keySha256=key,signatureSha256=sha(signature))
    require(len({row['keySha256'] for row in verified.values()})==3,
            'Producer, reviewer and admission authority must use distinct signing keys')
    return dict(allowedSignersSha256=signer_sha256,signatures=verified)


def persist(path, result, verification):
    require(path.is_absolute() and path.resolve()==path,'Admission registry must use its canonical path')
    record = canonical(dict(admission=result,authorityVerification=verification))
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
            existing = db.execute('SELECT body FROM admissions WHERE digest=?',(receipt,)).fetchone()
            cells = [(row['id'],result['commit'],row['revision'],receipt) for row in result['cells']]
            if existing is None:
                db.execute('INSERT INTO admissions(digest,body) VALUES (?,?)',(receipt,record))
                for row in cells:
                    conflict = db.execute('SELECT receipt FROM cells WHERE cell=? AND snapshot=?',row[:2]).fetchone()
                    require(conflict is None,'A different receipt already covers this cell and snapshot')
                    db.execute('INSERT INTO cells(cell,snapshot,revision,receipt) VALUES (?,?,?,?)',row)
            else:
                stored = db.execute('SELECT cell,snapshot,revision,receipt FROM cells WHERE receipt=?',(receipt,)).fetchall()
                require(existing==(record,) and sorted(stored)==sorted(cells),'Stored admission replay differs')
            db.commit()
        except BaseException:
            db.rollback()
            raise
    return dict(registryReceiptSha256=receipt,registeredCells=len(cells),authorityVerification=verification)


def register(args, result):
    from cohort_admission import write_result
    contents = {
        'producer':read_bounded(args.packet.absolute()/'packet.json'),
        'reviewer':read_bounded(args.review_evidence.absolute()/'review.json'),
        'admitter':read_bounded(args.authority.absolute()),
    }
    signatures = {role:getattr(args,role+'_signature') for role in NAMESPACES}
    verified = verify_signatures(result,contents,args.allowed_signers,args.allowed_signers_sha256,signatures)
    registry = external(args.registry,args.repo)
    target = external(args.out,args.repo)
    require(target!=registry,'Registry and export must have distinct paths')
    output = canonical(dict(result,**persist(registry,result,verified)))
    write_result(target,output)
    return sha(output)
