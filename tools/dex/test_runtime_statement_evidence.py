"""Controls for native runtime witnesses and exact statement mappings."""
import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from cell_review import canonical, sha
from flow_evidence import python_sites
from js_measurement import PARSER_SHA
from review_pack_measurement import SENSOR, StatementUnits
from runtime_python_trace import Trace
from runtime_statement_evidence import convert_ranges, mapped


class RuntimeStatementEvidenceTest(unittest.TestCase):
    @unittest.skipUnless(sys.version_info[:2]>=(3,11),'Requires exact CPython opcode positions')
    def test_python_same_line_async_and_transformed_code(self):
        source = b'''async def run(flag):
    if flag: forbidden()
    await checkpoint()
    return 2
    forbidden()
'''
        file = Path.cwd()/'test-runtime-owned.py'
        measurements = StatementUnits._report('python',python_sites(source,include_units=True))
        trace = Trace([('test-runtime-owned.py',file,source)])
        transform = source.replace(b'await checkpoint()',b'await alternate()').replace(b'return 2',b'return 3')

        async def checkpoint():
            await asyncio.sleep(0)

        def fixture():
            scope = {'checkpoint':checkpoint,'alternate':checkpoint}
            exec(compile(transform,str(file),'exec',dont_inherit=True),scope)
            self.assertEqual(asyncio.run(scope['run'](False)),3)
            self.assertFalse(trace.events['test-runtime-owned.py'])
            exec(compile(source,str(file),'exec',dont_inherit=True),scope)
            self.assertEqual(asyncio.run(scope['run'](False)),2)

        trace.run(fixture)
        witnesses = mapped(measurements,[list(row) for row in trace.events['test-runtime-owned.py']])
        executed = [row for row in measurements['units'] if f"statement-{row['ordinal']}" in witnesses]
        self.assertEqual([row['line'] for row in executed],[3,4])
        self.assertEqual(measurements['provenUnreachableSites'],1)

    def test_js_precise_entry_only_and_transformation_controls(self):
        source = ("const visited = [];\n"
                  "function live() { visited.push('test'); return; visited.push('unreachable'); }\n"
                  "function dormant() { visited.push('never'); }\n"
                  "function defaulted(_x = missing()) { visited.push('not entered'); }\n"
                  "async function resumed() { await Promise.resolve(); visited.push('later'); }\n"
                  "live();\ntry { defaulted(); } catch {}\nresumed();\n")
        parser = Path(os.environ['DEX_TEST_PARSER']).resolve()
        sensor = subprocess.run(['node',str(SENSOR),str(parser),PARSER_SHA],check=True,capture_output=True,
                                input=canonical(dict(source=source,extension='.cjs',includeUnits=True)))
        measurement = StatementUnits._report('javascript',json.loads(sensor.stdout))
        with TemporaryDirectory() as root:
            path = Path(root).resolve()
            fixture, request, result = path/'scope.cjs',path/'request.json',path/'capture.json'
            fixture.write_bytes(source.encode())
            command = ['node',str(SENSOR.with_name('runtime_js_runner.cjs')),str(request)]
            def capture(digest):
                request.write_bytes(canonical(dict(fixture=str(fixture),out=str(result),
                    sources=[dict(path='scope.cjs',absolute=str(fixture),sha256=digest)])))
                subprocess.run(command,check=True,capture_output=True,timeout=20)
                return json.loads(result.read_bytes())['rows']

            rows = capture(sha(source.encode()))
            self.assertEqual(len(rows),1)
            hits = mapped(measurement,rows[0]['ranges'])
            observed_lines = {row['line'] for row in measurement['units'] if f"statement-{row['ordinal']}" in hits}
            self.assertEqual(observed_lines,{2,5})
            self.assertEqual(measurement['provenUnreachableSites'],1)
            result.unlink()
            self.assertEqual(capture(sha((source+'\n').encode())),[])

    def test_utf16_checkout_offset_conversion(self):
        self.assertEqual(convert_ranges([['BLOCK',5,8]],'😀\r\nx();','😀\nx();'),[('BLOCK',4,7)])
        with self.assertRaisesRegex(ValueError,'text differs'):
            convert_ranges([['BLOCK',0,3]],'wrong','right')


if __name__=='__main__':
    unittest.main()
