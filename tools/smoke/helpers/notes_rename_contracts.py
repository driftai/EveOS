"""In-process Notes route contracts on fixture-owned synthetic files."""
import errno
import io
import json
from pathlib import Path
from unittest.mock import patch


def observe(notes, ops, root):
    root.mkdir(exist_ok=False)
    spatial = root/'notes'
    spatial.mkdir()
    meta = root/'runtime'/'notes-workspace.json'
    original = spatial/'original.txt'
    moved = spatial/'renamed.txt'
    original.write_bytes(b'Synthetic fixture content.\r\n')
    (spatial/'related.txt').write_bytes(b'Synthetic backlink.\r\n')
    (spatial/'occupied.txt').write_bytes(b'Must not overwrite.\r\n')

    class Response:
        client_address = ('127.0.0.1', 0)
        def __init__(self, body):
            raw = json.dumps(body).encode()
            self.headers = {'Content-Length': str(len(raw))}
            self.rfile, self.wfile = io.BytesIO(raw), io.BytesIO()
        def send_response(self, status): self.status = status
        def send_header(self, *_args): pass
        def end_headers(self): pass

    def rename(source, name, revision):
        handler = Response({'rootId': 'spatial', 'path': source, 'name': name, 'revision': revision})
        assert notes.handle_post_request(handler, '/api/notes/rename')
        return handler.status, json.loads(handler.wfile.getvalue())

    real_replace, hits = Path.replace, []
    def fail_metadata_replace(path, destination):
        if path == meta.with_suffix('.tmp') and destination == meta:
            assert moved.exists() and not original.exists()
            hits.append(path)
            raise OSError(errno.ENOSPC, 'synthetic failure', str(meta))
        return real_replace(path, destination)

    with patch.object(notes, '_project_root', return_value=root), patch.object(notes, '_spatial_root', return_value=spatial), \
            patch.object(notes, '_state_path', return_value=meta):
        revision = notes.read_note('spatial', 'original.txt')['entry']['revision']
        notes.toggle_favorite('spatial', 'original.txt')
        notes.link_notes('spatial:related.txt', 'spatial:original.txt')
        raw, metadata = original.read_bytes(), meta.read_bytes()
        stale, conflict = rename('original.txt', 'renamed.txt', 'stale-revision')
        assert stale == 409 and conflict['conflict'] is True and original.read_bytes() == raw and not moved.exists()
        ordinary, occupied = rename('original.txt', 'occupied.txt', revision)
        assert ordinary == 400 and occupied.get('code') is None and original.read_bytes() == raw
        assert (spatial/'occupied.txt').read_bytes() == b'Must not overwrite.\r\n'
        assert meta.read_bytes() == metadata
        with patch.object(Path, 'replace', fail_metadata_replace):
            partial, outcome = rename('original.txt', 'renamed.txt', revision)
        assert len(hits) == 1 and partial == 409 and outcome['ok'] is False and outcome['code'] == 'NOTES_RENAME_INCOMPLETE'
        assert outcome['oldPath'] == 'original.txt' and outcome['newPath'] == 'renamed.txt'
        assert 'Open the new location' in outcome['message'] and 'synthetic failure' not in json.dumps(outcome)
        assert str(root) not in json.dumps(outcome) and not original.exists() and moved.read_bytes() == raw
        assert meta.read_bytes() == metadata and ops.related('spatial:related.txt')['entries'][0]['broken'] is True
        # A normal subsequent rename uses the existing owner, remaps links, and returns its old success shape.
        ok, normal = rename('renamed.txt', 'original.txt', notes._revision(moved))
        assert ok == 200 and normal == {'ok': True, 'path': 'original.txt', 'message': 'Renamed to "original.txt".'}
        assert original.read_bytes() == raw and not moved.exists()
        assert ops.collection('favorites')['entries'][0]['path'] == 'original.txt'
        assert ops.related('spatial:related.txt')['entries'][0]['path'] == 'original.txt'
        normal_status, normal_rename = rename('original.txt', 'linked.txt', notes._revision(original))
        assert normal_status == 200 and normal_rename['ok'] is True
        assert ops.collection('favorites')['entries'][0]['path'] == 'linked.txt'
        assert ops.related('spatial:related.txt')['entries'][0]['path'] == 'linked.txt'
        assert (spatial/'linked.txt').read_bytes() == raw
        return {'partial': outcome, 'partialStatus': partial, 'normalStatus': ok, 'revisionConflictStatus': stale,
                'ordinaryCollisionStatus': ordinary, 'failpointHits': len(hits), 'exactContentPreserved': True,
                'metadataPredecessorPreserved': True}
