"""Disposable SQLite snapshot, with independent integrity/coverage checks."""
import sqlite3
from contextlib import closing
from pathlib import Path

SCHEMA = '''
CREATE TABLE snapshot (commit_id TEXT NOT NULL, tree_id TEXT NOT NULL, schema_version INTEGER NOT NULL);
CREATE TABLE cells (id TEXT PRIMARY KEY, path TEXT NOT NULL UNIQUE, oid TEXT NOT NULL,
 mode TEXT NOT NULL, bytes INTEGER, subsystem TEXT NOT NULL, category TEXT NOT NULL,
 placement TEXT NOT NULL, identity_state TEXT NOT NULL, basis TEXT NOT NULL,
 physical_lines INTEGER, assessment_state TEXT NOT NULL CHECK(assessment_state='not-assessed'));
CREATE INDEX cells_oid ON cells(oid);
CREATE INDEX cells_category ON cells(category);
CREATE INDEX cells_subsystem ON cells(subsystem);
'''


def build(path, commit, tree, rows):
    path = Path(path)
    with path.open('xb'):
        pass
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript(SCHEMA)
        db.execute('INSERT INTO snapshot VALUES (?,?,1)', (commit, tree))
        db.executemany('INSERT INTO cells VALUES (?,?,?,?,?,?,?,?,?,?,?,?)', rows)
        if db.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
            raise ValueError('Registry integrity check failed')
        if db.execute('SELECT COUNT(*) FROM cells').fetchone()[0] != len(rows):
            raise ValueError('Registry coverage mismatch')


def connect_readonly(path):
    db = sqlite3.connect(Path(path).resolve().as_uri() + '?mode=ro', uri=True)
    db.row_factory = sqlite3.Row
    return db


def report(path):
    with closing(connect_readonly(path)) as db:
        commit, tree, version = db.execute('SELECT * FROM snapshot').fetchone()
        counts = dict(db.execute('SELECT category, COUNT(*) FROM cells GROUP BY category'))
        identity_counts = dict(db.execute('SELECT identity_state, COUNT(*) FROM cells GROUP BY identity_state'))
        groups = [dict(x) for x in db.execute('''SELECT oid, COUNT(*) AS members FROM cells
            WHERE category='source-candidate' AND bytes>0 GROUP BY oid HAVING COUNT(*)>1 ORDER BY members DESC, oid''')]
        for group in groups:
            group['paths'] = [x[0] for x in db.execute('SELECT path FROM cells WHERE oid=? AND category=? ORDER BY path', (group['oid'], 'source-candidate'))]
        return {'schema':'eveos.dex.genesis.v1','commit':commit,'tree':tree,'registryVersion':version,
                'inventoryCount':sum(counts.values()),'categories':counts,'identityStates':identity_counts,
                'exactSourceBlobDuplicateCandidates':groups,'assessmentState':'not-assessed',
                'qualification':'NOT_QUALIFIED','healthScore':None}


def query(path, term, limit):
    with closing(connect_readonly(path)) as db:
        value = '%' + term.replace('\\','\\\\').replace('%','\\%').replace('_','\\_') + '%'
        return [dict(x) for x in db.execute("SELECT * FROM cells WHERE path LIKE ? ESCAPE '\\' OR id=? OR subsystem LIKE ? ESCAPE '\\' ORDER BY path LIMIT ?", (value, term, value, limit))]
