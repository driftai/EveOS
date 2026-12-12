"""Case-level evidence remains separate from assertion entry and sensitivity."""
import io
import os
from pathlib import Path
import platform
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from cell_review import canonical, sha
from runtime_python_trace import verified_test_links
from runtime_statement_evidence import python_fixture
from snapshot import Entry


class PythonExecutionLinks(unittest.TestCase):
    def test_discovery_refuses_an_alias_even_if_it_would_be_unique(self):
        from runtime_python_trace import discovery_ids

        class Disguised(unittest.TestCase):
            def id(self):
                return 'test_subject.Contract.test_optional'

        with self.assertRaisesRegex(ValueError, 'overrides'):
            list(discovery_ids(Disguised()))

    def test_successful_case_can_leave_an_assertion_unreached(self):
        files = {
            'subject.py': b'def answer():\n    return 42\n',
            'test_subject.py': b"""import unittest
from subject import answer

class Contract(unittest.TestCase):
    def test_optional(self):
        self.assertEqual(answer(), 42)
        if answer() == 0:
            self.assertEqual(answer(), -1)
"""
        }
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            sources = {}
            for name, data in files.items():
                file = root/name
                file.write_bytes(data)
                sources['tools/dex/'+name] = file,data,data
            events, env = python_fixture(Path(__file__).resolve().parents[2], root, sources,
                                         Path(os.environ['DEX_TEST_PARSER']), io.StringIO())
        rows = [dict(path=p,revision=sha(raw)[:40],events=events[p]) for p,(_,raw,_) in sources.items()]
        blobs = {sha(raw)[:40]:raw for raw in files.values()}
        entries = [Entry(r['path'],'100644','blob',r['revision'],len(blobs[r['revision']])) for r in rows]
        env.update(python=platform.python_version(), platform=platform.platform())

        def project(selected=rows, **override):
            raw = canonical(dict(fixture='dex-native',cells=selected,environment=dict(env,**override)))
            with patch('snapshot.git', side_effect=lambda repo,action,kind,oid:blobs[oid]):
                return verified_test_links(None,entries,[(sha(raw),raw)])

        target = rows[0]['path'],rows[0]['revision']
        group = project()[target]
        self.assertEqual(group['sensitivity'],'UNKNOWN')
        seen, missed = sorted(group['observations'],key=lambda x:x['assertionLine'])
        self.assertEqual(seen['assertionCall'],'OBSERVED_IN_SUITE')
        self.assertEqual(seen['successfulTest'],'test_subject.Contract.test_optional')
        self.assertEqual(missed['assertionCall'],'UNKNOWN')
        self.assertIsNone(missed['assertionCallSpan'])
        self.assertFalse(project(successfulTests=['other.Contract.test_optional']))
        self.assertFalse(project(rows[:1]))
        self.assertFalse(project(rows[1:]))
        self.assertFalse(project(python='other'))
        self.assertFalse(project(captureMode='aggregate'))
        empty = project([rows[0],dict(rows[1],events=[])])[target]
        self.assertTrue(all(x['assertionCall']=='UNKNOWN' for x in empty['observations']))
