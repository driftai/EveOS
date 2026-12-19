"""Recoverable whole-store transactions for cooperating local processes.

Callers must hold root_lock across recovery, state selection, validation and commit.
A caller must provide a semantic validator; content fingerprints alone are not
proof of complete application state. This is not hardware power-loss assurance.
"""
import hashlib
import json
import os
import shutil
import stat
import time
from pathlib import Path
from contextlib import contextmanager

MAX_ENTRIES = 250000
MAX_BYTES = 16 * 1024**3
CHUNK = 1024**2
_UNCONDITIONAL = object()
_COMPARE_PATH_HANDLE_CTIME = os.name != 'nt'


def require(ok, message):
    if not ok:
        raise ValueError(message)


class BusyError(TimeoutError):
    pass


class StaleGeneration(ValueError):
    pass


class InvalidCategoryRepresentation(ValueError):
    """Category scope cannot be represented without changing the input."""


class UncertainTransaction(ValueError):
    pass

def regular(st):
    return stat.S_ISREG(st.st_mode) and st.st_nlink == 1 and not getattr(st,'st_file_attributes',0)&0x400

@contextmanager
def root_lock(root, timeout=10):
    root=Path(root)
    require(root.is_absolute() and root.resolve()==root and root.parent.is_dir(),'Invalid lock root')
    path=root.with_name('.'+root.name+'.dex-lock')
    if path.exists() or path.is_symlink():require(regular(path.lstat()),'Invalid lock file')
    fd=os.open(path,os.O_CREAT|os.O_RDWR|getattr(os,'O_NOFOLLOW',0)|getattr(os,'O_BINARY',0),0o600)
    acquired=False
    try:
        require(regular(os.fstat(fd)) and regular(path.lstat()) and os.path.samestat(os.fstat(fd),path.lstat()),'Lock file identity mismatch')
        until=time.monotonic()+timeout
        while True:
            try:
                if os.name=='nt':
                    import msvcrt
                    os.lseek(fd,0,os.SEEK_SET);msvcrt.locking(fd,msvcrt.LK_NBLCK,1)
                else:
                    import fcntl
                    fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
                acquired=True;break
            except OSError as exc:
                if exc.errno not in (11,13,35,36) and getattr(exc,'winerror',None) not in (32,33):raise
                if time.monotonic()>=until:raise BusyError('Store lock busy') from exc
                time.sleep(.025)
        require(os.path.samestat(os.fstat(fd),path.lstat()),'Lock identity changed')
        yield
    finally:
        try:
            if acquired:
                if os.name=='nt':
                    import msvcrt
                    os.lseek(fd,0,os.SEEK_SET);msvcrt.locking(fd,msvcrt.LK_UNLCK,1)
                else:
                    import fcntl
                    fcntl.flock(fd,fcntl.LOCK_UN)
        finally:os.close(fd)

def ordinary(path, directory=True):
    st=path.lstat()
    require(not stat.S_ISLNK(st.st_mode) and not getattr(st,'st_file_attributes',0)&0x400,'Redirected entry')
    require(stat.S_ISDIR(st.st_mode) if directory else stat.S_ISREG(st.st_mode) and st.st_nlink==1,'Nonordinary entry')
    return st

def exists(path): return path.exists() or path.is_symlink()

def stamp(st):return (st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns,st.st_ctime_ns)

@contextmanager
def read_stable_file(path, before, identity_error, changed_error, *, path_error=None):
    """Check object identity across path and handle and full stability within each."""
    with path.open('rb') as fp:
        first = os.fstat(fp.fileno())
        opened = stamp(first)
        # Windows path and handle stat can report different ctime values.
        fields = slice(None) if _COMPARE_PATH_HANDLE_CTIME else slice(4)
        require(regular(first) and opened[fields] == before[fields], identity_error)
        yield fp
        last = os.fstat(fp.fileno())
        require(regular(last) and stamp(last) == opened, changed_error)
    require(stamp(ordinary(path, False)) == before, path_error or changed_error)


def scan(root,max_entries=MAX_ENTRIES,max_bytes=MAX_BYTES):
    """Same file-only fingerprint encoding as 4X/Y, streaming bytes; no per-file cap.
    Empty dirs are not part of the generation identity. Reparse points/hardlinks denied.
    """
    root=Path(root);ordinary(root);pending=[root];files=[];count=total=0
    while pending:
        d=pending.pop();ordinary(d)
        with os.scandir(d) as entries:
            for e in entries:
                p=Path(e.path);count+=1;require(count<=max_entries,'Qualification entry budget')
                if e.is_dir(follow_symlinks=False):ordinary(p);pending.append(p);continue
                st=ordinary(p,False);total+=st.st_size;require(total<=max_bytes,'Qualification byte budget')
                files.append((p.relative_to(root).as_posix(),p,stamp(st)))
    h=hashlib.sha256();h.update(b'[')
    for i,(rel,p,initial) in enumerate(sorted(files)):
        require(stamp(ordinary(p,False))==initial,'File changed before hash')
        data=hashlib.sha256();read=0
        with read_stable_file(p,initial,'File identity changed','File changed during hash',path_error='File changed after hash') as fp:
            while True:
                chunk=fp.read(CHUNK)
                if not chunk:break
                read+=len(chunk);require(read<=initial[2],'File grew during hash');data.update(chunk)
            require(read==initial[2],'File changed during hash')
        if i:h.update(b',')
        h.update(json.dumps([rel,data.hexdigest()],separators=(',',':')).encode())
    h.update(b']');return {'count':len(files),'sha256':h.hexdigest()}


class Transaction:
    def __init__(self,root):
        self.root=Path(root)
        require(self.root.is_absolute() and self.root.resolve()==self.root and self.root.parent.is_dir(),'Invalid root')
        self.control=self.root.with_name('.'+self.root.name+'.dex-prototype')
        self.stage=self.control/'stage'; self.backup=self.control/'backup'; self.plan=self.control/'plan.json'
        self.tmp=self.control/'plan.tmp'

    def snapshot(self,path):return scan(path) if exists(path) else None

    def check_layout(self):
        if exists(self.root):ordinary(self.root)
        if not exists(self.control):return
        ordinary(self.control)
        require({p.name for p in self.control.iterdir()}<={'stage','backup','plan.json','plan.tmp'},'Unknown transaction contents')
        for p in (self.stage,self.backup):
            if exists(p):ordinary(p)
        for p in (self.plan,self.tmp):
            if exists(p):require(ordinary(p,False).st_size<4096,'Invalid journal size')

    def read_plan(self):
        def unique(pairs):
            record = dict(pairs)
            require(len(record)==len(pairs), 'Invalid plan: duplicate key')
            return record
        j=json.loads(self.plan.read_text(encoding='utf-8'), object_pairs_hook=unique)
        require(isinstance(j,dict) and set(j)=={'schema','old','new'} and
                type(j['schema']) is int and j['schema']==1, 'Invalid plan')
        old,new=j['old'],j['new']
        for item in (old,new):
            if item is not None:
                require(isinstance(item,dict) and set(item)=={'count','sha256'} and type(item['count']) is int and item['count']>=0 and isinstance(item['sha256'],str) and len(item['sha256'])==64 and all(c in '0123456789abcdef' for c in item['sha256']),'Invalid generation fingerprint')
        require(new is None or new['count']>0, 'Invalid plan: empty target')
        return old,new

    def cleanup(self, *, expected=None):
        # Validate the complete journal and both trees before the first deletion.
        # An intent can have an unfinished stage but never an unbound backup.
        self.check_layout()
        old,new=self.read_plan()
        require(expected is None or expected==(old,new), 'Transaction plan changed')
        for path, generation in ((self.stage,new),(self.backup,old)):
            if exists(path):
                actual=scan(path)
                require(actual==generation or (path==self.stage and new is None),
                        'Ambiguous generation; preserve all evidence')
        for p in (self.stage,self.backup):
            if exists(p):shutil.rmtree(p)
        if exists(self.tmp):self.tmp.unlink()
        self.plan.unlink();self.control.rmdir()

    def write_plan(self,old,new):
        with self.tmp.open('x',encoding='utf-8') as fp:
            json.dump({'schema':1,'old':old,'new':new},fp,sort_keys=True);fp.flush();os.fsync(fp.fileno())
        os.replace(self.tmp,self.plan)

    def recover(self):
        return self._recover(report=False)

    def recover_outcome(self):
        """Internal return-only evidence; caller holds the usual root lock."""
        return self._recover(report=True)

    def _recover(self, *, report):
        def result(verdict, *, disposition=None, old=None, new=None, active=None, verified=False, cleaned=False):
            if not report:
                return verdict
            return {
                'legacyVerdict': verdict, 'disposition': disposition or verdict,
                'oldFingerprint': old, 'newFingerprint': new, 'verifiedActiveFingerprint': active,
                'verificationComplete': verified, 'cleanupComplete': cleaned,
                # The v1 plan does not retain these identities; do not guess.
                'transactionId': None, 'checkpoint': None, 'resultingGeneration': None,
                'writeAuthorized': False, 'settlementAuthorized': False, 'rollbackAuthorized': False,
            }
        self.check_layout()
        if not self.control.exists():return result('NO_TRANSACTION')
        if not any(self.control.iterdir()):
            self.control.rmdir();return result('EMPTY_CONTROL_RETIRED',cleaned=True)
        if not self.plan.exists():
            # A crash during initial intent creation or final cleanup must not
            # delete an unrecognized directory or guess which generation wins.
            raise ValueError('Unmarked transaction; manual inspection required')
        old,new=self.read_plan()
        active=self.snapshot(self.root);backup=self.snapshot(self.backup)
        disposition=None
        if new is not None and active==new:
            verdict='NEW_COMMITTED'
            # The existing legacy result is preserved; byte equality alone
            # cannot attribute an observed winner to an old/new movement.
            disposition='MATCHED_BOTH_NOT_ATTRIBUTED' if old==new else 'TARGET_OBSERVED'
        elif active==old and backup is None:
            verdict='OLD_PRESERVED'
        elif active is None and old is not None and backup==old and new is not None:
            # Preserve even the original layout if prepared bytes conflict.
            require(not exists(self.stage) or self.snapshot(self.stage)==new,
                    'Ambiguous generation; preserve all evidence')
            self.backup.rename(self.root)
            active=self.snapshot(self.root)
            require(active==old,'Rollback fingerprint mismatch');verdict='OLD_RESTORED'
        else:
            raise ValueError('Ambiguous generation; preserve all evidence')
        self.cleanup(expected=(old,new))
        return result(verdict,disposition=disposition,old=old,new=new,active=active,verified=True,cleaned=True)

    def save(self,write,validate,checkpoint=lambda phase:None,*,expected=_UNCONDITIONAL):
        self.recover();old=self.snapshot(self.root)
        # Use the same captured generation for precondition and journal intent.
        # The caller must hold the root lock; do not trust a cached fingerprint.
        if expected is not _UNCONDITIONAL and expected != old:
            raise StaleGeneration('Generation changed; reload and resolve conflict')
        self.control.mkdir();self.write_plan(old,None);checkpoint('intent')
        result=write(self.stage)
        require(result.get('ok') is True,'Stage writer failed')
        checkpoint('staged')
        validate(self.stage)
        new=self.snapshot(self.stage);require(new is not None and new['count']>0,'Empty staged generation')
        require(self.snapshot(self.root)==old,'Active generation changed during staging')
        self.write_plan(old,new);checkpoint('prepared')
        if old is not None:self.root.rename(self.backup)
        checkpoint('old-moved')
        self.stage.rename(self.root);checkpoint('new-promoted')
        require(self.snapshot(self.root)==new,'Promoted generation differs')
        checkpoint('verified')
        self.cleanup(expected=(old,new));checkpoint('complete')
        return result
