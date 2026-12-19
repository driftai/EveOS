"""Exercise Reader publication and startup reconciliation with disposable files only."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import patch
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1] / 'World-Book'
sys.path.insert(0, str(ROOT))
from worldbook_runtime.bootstrap import load_runtime


def runtime_at(root):
    runtime = load_runtime()
    runtime.update(NARRATION_DOCUMENTS_DIR=root/'reader', RECOVERY_TEMP_DIR=root/'temporary',
                   RECOVERY_ROLLBACKS_DIR=root/'rollbacks')
    return runtime


def fixture(root, title='Incoming'):
    member = 'data/narration_documents/'
    parts = {'reader-incoming-12345/meta.json':json.dumps(dict(id='reader-incoming-12345', title=title)).encode(),
             'reader-incoming-12345/text.txt':title.encode()}
    target = root/'incoming.zip'
    records = []
    with ZipFile(target,'w') as archive:
        for relative, payload in parts.items():
            path = member+relative
            archive.writestr('recovery/'+path,payload)
            records.append(dict(path=path, relativePath=relative, sha256=hashlib.sha256(payload).hexdigest()))
    manifest = dict(narrationDocuments=dict(files=records))
    (root/'manifest.json').write_text(json.dumps(manifest),encoding='utf-8')


def publish(root, runtime):
    with ZipFile(root/'incoming.zip') as archive:
        return runtime['restore_narration_documents'](archive,'recovery',
            json.loads((root/'manifest.json').read_text(encoding='utf-8')))


def interruption(root, phase):
    runtime = runtime_at(root)
    replacement = Path.replace

    def stop(source, target):
        if target==runtime['NARRATION_DOCUMENTS_DIR'] and source.name=='incoming':
            if phase=='promoted':
                replacement(source,target)
            os._exit(73)
        return replacement(source,target)

    with patch.object(Path,'replace',stop):
        publish(root,runtime)
    raise AssertionError('Publication did not reach the process termination point')


def read_title(runtime):
    records=runtime['list_narration_documents']()
    assert len(records)==1
    return records[0]['title']


def rollback_titles(root):
    titles=[]
    for file in sorted((root/'rollbacks').glob('narration-*.zip')):
        with ZipFile(file) as archive:
            assert archive.testzip() is None
            titles.extend(json.loads(archive.read(name))['title'] for name in archive.namelist() if name.endswith('/meta.json'))
    return titles


def assert_rejected(action, expected):
    try:
        action()
    except ValueError as error:
        assert expected in str(error), str(error)
    else:
        raise AssertionError('Reader accepted a recovery state that must be preserved')


def protected_recovery_states(root):
    for case, expected in (
        ('unknown-owner', 'could not be authenticated'),
        ('unexpected-object', 'unexpected object'),
        ('competing-libraries', 'competing active data'),
    ):
        destination = root/case
        destination.mkdir()
        runtime = runtime_at(destination)
        live = runtime['NARRATION_DOCUMENTS_DIR']
        journal = runtime['reader_restore_journal']()
        journal.mkdir()
        marker = 'foreign owner' if case=='unknown-owner' else runtime['READER_RESTORE_MARKER']
        (journal/'owner').write_text(marker, encoding='utf-8')
        incoming = journal/'incoming'
        if case=='unexpected-object':
            incoming.write_text('retain object', encoding='utf-8')
        elif case=='competing-libraries':
            for directory in (incoming, journal/'previous', live):
                directory.mkdir()
                (directory/'preserve.txt').write_text(directory.name, encoding='utf-8')

        def retained():
            return {file.relative_to(destination):file.read_bytes()
                    for file in destination.rglob('*') if file.is_file()}

        before = retained()
        assert_rejected(runtime['reconcile_reader_restore'], expected)
        assert retained()==before

    destination = root/'ordinary-file'
    destination.mkdir()
    runtime = runtime_at(destination)
    live = runtime['NARRATION_DOCUMENTS_DIR']
    live.write_text('leave this file intact', encoding='utf-8')
    fixture(destination)
    assert_rejected(lambda: publish(destination, runtime), 'ordinary directory')
    assert live.read_text(encoding='utf-8')=='leave this file intact'
    assert not runtime['reader_restore_journal']().exists()


def run():
    with TemporaryDirectory(prefix='eveos-reader-recovery-') as temporary:
        sandbox=Path(temporary)
        for index, (phase, result) in enumerate([('gap','Prior'),('promoted','Incoming')]):
            root=sandbox/str(index)
            root.mkdir()
            writer=runtime_at(root)
            writer['save_narration_document']('Prior','Prior text')
            fixture(root)
            process=subprocess.run([sys.executable,'-B',__file__,'--interrupt',str(root),phase],timeout=20)
            assert process.returncode==73
            recovered=runtime_at(root)
            assert recovered['reader_restore_journal']().exists()
            recovered['reconcile_reader_restore']()
            assert read_title(recovered)==result
            assert not recovered['reader_restore_journal']().exists()
            assert rollback_titles(root)==['Prior']

        protected_recovery_states(sandbox)

        root=sandbox/'recovery-concurrency'
        root.mkdir()
        runtime=runtime_at(root)
        runtime['save_narration_document']('Prior','Prior text')
        fixture(root)
        catalog=Path.replace

        def fail_publication(source,target):
            if target==runtime['NARRATION_DOCUMENTS_DIR'] and source.name=='incoming':
                raise OSError('synthetic new library publication failure')
            return catalog(source,target)

        with patch.object(Path,'replace',fail_publication):
            try:
                publish(root,runtime)
            except OSError as error:
                assert 'new library publication failure' in str(error)
            else:
                raise AssertionError('Publication failure was swallowed')
        assert read_title(runtime)=='Prior' and not runtime['reader_restore_journal']().exists()

        def fail_publication_and_rollback(source,target):
            if target==runtime['NARRATION_DOCUMENTS_DIR'] and source.name in {'incoming','previous'}:
                raise OSError('synthetic '+source.name+' rename failure')
            return catalog(source,target)

        with patch.object(Path,'replace',fail_publication_and_rollback):
            try:
                publish(root,runtime)
            except OSError as error:
                assert 'previous rename failure' in str(error)
            else:
                raise AssertionError('Compound failure was swallowed')
        assert (runtime['reader_restore_journal']()/'previous').is_dir()
        assert rollback_titles(root)==['Prior','Prior']
        assert read_title(runtime)=='Prior'

        gap, reader_started, reader_finished, allow_publication = (Event() for _ in range(4))

        def suspend(source,target):
            if source.name=='incoming' and target==runtime['NARRATION_DOCUMENTS_DIR']:
                gap.set()
                assert allow_publication.wait(5)
            return catalog(source,target)

        def read_concurrently():
            reader_started.set()
            value=read_title(runtime)
            reader_finished.set()
            return value

        with ThreadPoolExecutor(max_workers=2) as pool, patch.object(Path,'replace',suspend):
            restore=pool.submit(publish,root,runtime)
            try:
                assert gap.wait(5)
                reader=pool.submit(read_concurrently)
                assert reader_started.wait(5) and not reader_finished.wait(.15)
            finally:
                allow_publication.set()
            assert restore.result(timeout=5)[0]==2 and reader.result(timeout=5)=='Incoming'

        fixture(root,'Repeat')
        assert publish(root,runtime)[0]==2 and read_title(runtime)=='Repeat'
        assert sorted(rollback_titles(root))==['Incoming','Prior','Prior','Prior']


if __name__=='__main__':
    if len(sys.argv)>1 and sys.argv[1]=='--interrupt':
        interruption(Path(sys.argv[2]),sys.argv[3])
    else:
        run()
        print('WORLD_BOOK_READER_RECOVERY_PASS process_interruptions=2 handled_fault=1 rollback_retry=1 concurrent_read=1 repeated_restore=1 preserved_rejections=4')
