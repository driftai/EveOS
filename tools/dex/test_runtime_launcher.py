"""Native controls for the pinned direct-launcher receipt route."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from runtime_launcher import (CASE, DIRECT_NAME, IMPORT_NAME, PATTERN, SOURCE, SOURCE_BLOB, SOURCE_SHA,
                              capture_environment, launcher_span, verify_environment, verify_events, validate_inventory)
from runtime_python_trace import capture_environment as capture_discovery, verify_capture_environment


class RegisteredLauncherTest(unittest.TestCase):
    def test_exact_launcher_and_named_import_contrast(self):
        directory=Path(__file__).resolve().parent
        source=directory/Path(SOURCE).name
        raw=source.read_bytes()
        self.assertEqual(sha256(raw.replace(b'\r\n',b'\n')).hexdigest(),SOURCE_SHA)
        spec=dict(start=str(directory),pattern=PATTERN,sources=[[SOURCE,str(source),sha256(raw).hexdigest()]])
        with TemporaryDirectory(prefix='dex-launcher-control-') as tmp:
            request,output=Path(tmp)/'request.json',Path(tmp)/'output.json'
            def invoke(data):
                request.write_text(json.dumps(data),encoding='utf-8')
                output.unlink(missing_ok=True)
                return subprocess.run([sys.executable,'-I','-B',str(directory/'runtime_python_trace.py'),str(request),str(output)],
                                      capture_output=True,timeout=90,check=False,cwd=directory.parents[1])
            result=invoke(spec)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)
            data=json.loads(output.read_bytes())
            env=capture_environment(data)
            self.assertEqual(data['successfulTests'],[DIRECT_NAME])
            self.assertEqual(env['importContrast']['successfulTests'],[IMPORT_NAME])
            positive=data['events'][SOURCE]; negative=env['importContrast']['events']
            span=launcher_span(raw)
            verify_events(raw,positive,negative)
            from flow_evidence import python_sites
            from runtime_python_trace import match
            units=[dict(unit,ordinal=i) for i,unit in enumerate(python_sites(raw,include_units=True)['units'],1)]
            [site]=[u for u in units if [u['line'],u['column'],u['endLine'],u['endColumn']]==span]
            self.assertIn(site['ordinal'],match(units,positive))
            self.assertNotIn(site['ordinal'],match(units,negative))
            for bad in (dict(spec,sources=[[SOURCE,str(source),'0'*64]]),dict(spec,start=tmp),
                        dict(spec,sources=[[SOURCE,str(source.with_name('test_flow_evidence.py')),sha256(raw).hexdigest()]]),
                        dict(spec,sources=[[SOURCE,str(source),sha256(raw).hexdigest()]]*2),
                        dict(spec,pattern='@unregistered-launcher')):
                with self.subTest(request=bad):
                    self.assertNotEqual(invoke(bad).returncode,0)
                    self.assertFalse(output.exists())
            for changed in (dict(env,successfulTests=[IMPORT_NAME]),dict(env,launcherRoute='dex-native'),
                            dict(env,registeredTestPattern='test*.py'),dict(env,captureMode='fresh-interpreter'),
                            dict(env,importContrast=dict(env['importContrast'],successfulTests=[DIRECT_NAME]))):
                with self.assertRaises(ValueError): verify_environment(changed)
            with self.assertRaises(ValueError): verify_events(raw,negative,negative)
            with self.assertRaises(ValueError): verify_events(raw,positive,positive)
            with self.assertRaises(ValueError): verify_events(raw+b'\n',positive,negative)

    def test_discovery_environment_stays_separate(self):
        data=dict(pattern='test_documentation_renderer_scope.py',tests=1,successfulTests=[IMPORT_NAME])
        env=capture_discovery(data,data['pattern'])
        self.assertEqual(env,dict(tests=1,successfulTests=[IMPORT_NAME],captureMode='fresh-interpreter',
                                  registeredTestPattern=data['pattern']))
        verify_capture_environment(env,data['pattern'])
        with self.assertRaises(ValueError): verify_capture_environment(env,PATTERN)
        with self.assertRaises(ValueError): verify_capture_environment(dict(env,launcherRoute='dex-renderer-direct-launcher'),data['pattern'])

    def test_inventory_requires_exact_source(self):
        from types import SimpleNamespace
        from runtime_launcher import OWNER
        entry=SimpleNamespace(mode='100644',oid=SOURCE_BLOB)
        validate_inventory({SOURCE:entry,OWNER:entry})
        for invalid in ({SOURCE:entry}, {SOURCE:SimpleNamespace(mode='100755',oid=SOURCE_BLOB),OWNER:entry},
                        {SOURCE:SimpleNamespace(mode='100644',oid='0'*40),OWNER:entry}):
            with self.assertRaises(ValueError): validate_inventory(invalid)
