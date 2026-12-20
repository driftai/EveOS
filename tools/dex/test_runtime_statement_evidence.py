"""Controls for native runtime witnesses and exact statement mappings."""
import asyncio
from io import StringIO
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
from runtime_statement_evidence import callback_events, canonical_callbacks, convert_ranges, mapped, python_fixture


class RuntimeStatementEvidenceTest(unittest.TestCase):
    def test_browser_coverage_rejects_aliases_and_out_of_bounds_ranges(self):
        collector = Path(__file__).resolve().parents[1]/'fixtures/storage/statement_coverage.cjs'
        program = """
          const assert = require('node:assert/strict');
          const {eligibleScript,rangesFor}=require(process.argv[1]);
          const url='http://127.0.0.1:1234/test.js';
          const event={url,startLine:0,startColumn:0,executionContextAuxData:{isDefault:true}};
          const bound={path:'test.js'}, served=new Set([url]);
          assert.equal(eligibleScript(event,bound,served),true);
          for (const mutation of [{hasSourceURL:true},{sourceMapURL:'generated.map'},{startLine:2},
            {executionContextAuxData:{isDefault:false}},{url:'http://127.0.0.1:1234/impostor.js'}]){
              assert.equal(!!eligibleScript({...event,...mutation},bound,served),false);
          }
          const r=(startOffset,endOffset,count)=>({startOffset,endOffset,count});
          const functions=[{functionName:'f',isBlockCoverage:true,ranges:[r(0,15,1),r(4,7,0),r(5,6,1),r(9,20,1)]}];
          assert.deepEqual(rangesFor(functions,15),[['ENTRY',0,15]]);
        """
        subprocess.run(['node','-e',program,str(collector)],check=True,capture_output=True,timeout=15)

    @unittest.skipUnless(sys.version_info[:2]>=(3,11),'Requires exact CPython opcode positions')
    def test_python_same_line_async_and_transformed_code(self):
        source = b'''async def run(flag):
    if not flag and forbidden(): forbidden()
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
            self.assertEqual(asyncio.run(scope['run'](True)),3)
            self.assertFalse(trace.events['test-runtime-owned.py'])
            exec(compile(source,str(file),'exec',dont_inherit=True),scope)
            self.assertEqual(asyncio.run(scope['run'](True)),2)

        trace.run(fixture)
        witnesses = mapped(measurements,[list(row) for row in trace.events['test-runtime-owned.py']])
        executed = [row for row in measurements['units'] if f"statement-{row['ordinal']}" in witnesses]
        self.assertEqual([(row['line'],row['kind']) for row in executed],[(2,'If'),(3,'Expr'),(4,'Return')])
        self.assertEqual(measurements['provenUnreachableSites'],1)

    @unittest.skipUnless(sys.version_info[:2]>=(3,11),'Requires exact CPython opcode positions')
    def test_python_entry_expression_does_not_credit_unentered_bodies(self):
        source = b"""def entry(manager, values):
    for value in values: forbidden()
    with manager:
        return values
"""
        file = Path.cwd()/'test-runtime-entry.py'
        from contextlib import nullcontext
        trace = Trace([('test-runtime-entry.py',file,source)])
        def fixture():
            scope = {}
            exec(compile(source,str(file),'exec',dont_inherit=True),scope)
            self.assertEqual(scope['entry'](nullcontext(),[]),[])
        trace.run(fixture)
        measurement=StatementUnits._report('python',python_sites(source,include_units=True))
        matches=mapped(measurement,[list(row) for row in trace.events['test-runtime-entry.py']])
        observed={(row['line'],row['kind']) for row in measurement['units'] if f"statement-{row['ordinal']}" in matches}
        self.assertIn((2,'For'),observed)
        self.assertNotIn((2,'Expr'),observed)
        self.assertIn((3,'With'),observed)
        self.assertIn((4,'Return'),observed)

    def test_python_try_attribution_requires_a_protected_statement(self):
        source=b'def run():\n    try:\n        callback()\n    finally:\n        pass\n'
        measurement=StatementUnits._report('python',python_sites(source,include_units=True))
        trace=Trace([('try-control',Path.cwd()/'try-control.py',source)])

        def fixture():
            scope={'callback':lambda: None}
            exec(compile(source,str(Path.cwd()/'try-control.py'),'exec',dont_inherit=True),scope)
            self.assertFalse(mapped(measurement,[list(row) for row in trace.events['try-control']]))
            scope['run']()

        trace.run(fixture)
        self.assertEqual(set(mapped(measurement,[list(row) for row in trace.events['try-control']])),
                         {'statement-1','statement-2'})

    @unittest.skipUnless(sys.version_info[:2]>=(3,11),'Requires exact CPython opcode positions')
    def test_python_try_entry_can_use_first_protected_condition(self):
        source = b"""def check(flag):
    try:
        if not flag:
            forbidden()
        return 3
    finally:
        pass
"""
        file = Path.cwd()/'dex-protected-condition.py'
        trace = Trace([('protected-condition',file,source)])
        measurement = StatementUnits._report('python',python_sites(source,include_units=True))

        def observations():
            units = mapped(measurement,[list(row) for row in trace.events['protected-condition']])
            return {(row['line'],row['kind']) for row in measurement['units']
                    if f"statement-{row['ordinal']}" in units}

        def fixture():
            scope = {}
            exec(compile(source,str(file),'exec',dont_inherit=True),scope)
            self.assertNotIn((2,'Try'),observations())
            self.assertEqual(scope['check'](True),3)

        trace.run(fixture)
        matched = observations()
        self.assertIn((2,'Try'),matched)
        self.assertIn((3,'If'),matched)
        self.assertNotIn((4,'Expr'),matched)

    def test_python_fixture_captures_module_initialization(self):
        with TemporaryDirectory(prefix='dex-python-startup-') as temporary:
            directory=Path(temporary).resolve()
            raw=b'from math import sqrt\nanswer = int(sqrt(25))\n'
            module=directory/'target.py'
            module.write_bytes(raw)
            (directory/'test_target.py').write_text(
                'import unittest\nimport target\nfrom runtime_python_trace import Trace\n'
                'class TestStart(unittest.TestCase):\n'
                '    def test_import(self):\n'
                '        self.assertEqual(Trace([]).run(lambda: target.answer), 5)\n',
                encoding='utf-8')
            repo=Path(__file__).resolve().parents[2]
            log=StringIO()
            found,context=python_fixture(repo,directory,{'target.py':(module,raw,raw)},
                                        Path(os.environ['DEX_TEST_PARSER']),log)
            self.assertEqual(context['tests'],1)
            self.assertEqual(context['successfulTests'],['test_target.TestStart.test_import'])
            measurement=StatementUnits._report('python',python_sites(raw,include_units=True))
            self.assertEqual(set(mapped(measurement,found['target.py'])),{'statement-1','statement-2'})

    def test_expression_points_prove_only_their_owning_statement(self):
        source = ("function evaluate(flag) {\n"
                  "  for (const entry of (flag ? items() : [])) { dormant(); }\n"
                  "  return flag && check() ? view['journal'] : (() => { return isolated(); })();\n"
                  "}\n")
        command=['node',str(SENSOR),os.environ['DEX_TEST_PARSER'],PARSER_SHA]
        compiled=subprocess.run(command,input=canonical(dict(source=source,extension='.cjs',includeUnits=True)),
                                capture_output=True,check=True,timeout=15)
        measurement=StatementUnits._report('javascript',json.loads(compiled.stdout))

        def hits(expression):
            start=source.index(expression)
            observed=mapped(measurement,[['POINT',start,start+1]])
            return {(row['line'],row['kind']) for row in measurement['units']
                    if f"statement-{row['ordinal']}" in observed}

        self.assertEqual(hits('items()'),{(2,'ForOfStatement')})
        self.assertEqual(hits('check()'),{(3,'ReturnStatement')})
        self.assertEqual(hits("['journal']"),{(3,'ReturnStatement')})
        self.assertEqual(hits('dormant()'),{(2,'ExpressionStatement')})
        self.assertEqual(len(hits('isolated()')),1)
        returns=[row for row in measurement['units'] if row['kind']=='ReturnStatement']
        outer=next(row for row in returns if row['start']==source.index('return flag'))
        start=source.index('isolated()')
        self.assertNotIn(f"statement-{outer['ordinal']}",mapped(measurement,[['POINT',start,start+1]]))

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
            def capture(digest, points=False):
                request.write_bytes(canonical(dict(fixture=str(fixture),out=str(result),statementPoints=points,
                    sources=[dict(path='scope.cjs',absolute=str(fixture),sha256=digest,
                                  pointLocations=[(unit['line']-1,unit['column']) for unit in measurement['units']])])))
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
            result.unlink()
            rows=capture(sha(source.encode()),points=True)
            exact=[row for row in rows if any(hit[0]=='POINT' for hit in row['ranges'])]
            self.assertEqual(len(exact),1)
            reached={event[1] for event in exact[0]['ranges']}
            self.assertIn(source.index('live();'),reached)
            self.assertNotIn(source.index("visited.push('never')"),reached)

    def test_page_callback_replay_binds_the_executed_literal_and_leaves_branches_unobserved(self):
        repo=Path(__file__).resolve().parents[2]
        source = r'''const {createRequire}=require('node:module');
const req=createRequire(process.cwd()+'/package.json');
const {chromium}=req('playwright');
const helper=req('./tools/fixtures/storage/statement_callbacks.cjs');
(async function exerciseCallbackBoundary(){
    const browser=await chromium.launch();
    try {
        const page=await helper.fixturePage(await browser.newContext());
        const on=await page.evaluate(async n=>{
            const value=n+2;
            if (n<0) throw Error('unentered witness');
            return value;
        },2);
        const copied=()=>{ return 81; };
        const unsupported=await page.evaluate(copied);
        if (on!==4 || unsupported!==81) throw Error('unexpected browser result');
        if (await require('./owned.cjs')(page)!==71) throw Error('registered helper result');
        if (await require('./other.cjs')(page)!==71) throw Error('unregistered helper result');
        await page.evaluate(()=>{ return 90; });
        await page.evaluate(()=>{ return 90; });
    } finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
'''
        with TemporaryDirectory(prefix='dex-page-callback-') as root:
            directory=Path(root).resolve()
            fixture,request,result=(directory/name for name in ('fixture.cjs','request.json','capture.json'))
            checkout=source.replace('\n','\r\n')
            fixture.write_bytes(checkout.encode())
            exported = 'module.exports = page => page.evaluate(() => { return 71; });'
            helper = directory/'owned.cjs'
            helper.write_bytes(exported.encode())
            (directory/'other.cjs').write_bytes(exported.encode())
            request.write_bytes(canonical(dict(fixture=str(fixture),out=str(result),pageCallbackPaths=['fixture.cjs','owned.cjs'],
                sources=[dict(path=name,absolute=str(file),sha256=sha(file.read_bytes()))
                         for name,file in (('fixture.cjs',fixture),('owned.cjs',helper))])))
            command=['node',str(repo/'tools/dex/runtime_js_runner.cjs'),str(request)]
            run=subprocess.run(command,cwd=repo,capture_output=True,timeout=25)
            self.assertEqual(run.returncode,0,run.stderr.decode(errors='replace'))
            by_path=json.loads(result.read_bytes())['pageCallbacksByPath']
            self.assertEqual(set(by_path),{'fixture.cjs','owned.cjs'})
            self.assertEqual(len(by_path['owned.cjs']),1)
            self.assertIn(['POINT',exported.index('return'),exported.index('return')+1],
                          callback_events(by_path['owned.cjs'],exported))
            records=by_path['fixture.cjs']
        self.assertEqual(len(records),1)
        verified=canonical_callbacks(records,checkout,source)
        points={event[1] for event in callback_events(verified,source)}
        self.assertIn(source.index('n+2'),points)
        parser=Path(os.environ['DEX_TEST_PARSER']).resolve()
        process=subprocess.run(['node',str(SENSOR),str(parser),PARSER_SHA],check=True,capture_output=True,
            input=canonical(dict(source=source,extension='.cjs',includeUnits=True)))
        measurement=StatementUnits._report('javascript',json.loads(process.stdout))
        branch=next(unit for unit in measurement['units'] if unit['start']==source.index('if (n<0)'))
        reached=mapped(measurement,callback_events(verified,source))
        key=f"statement-{branch['ordinal']}"
        self.assertIn(key,reached)
        point=source.index('n<0')
        self.assertEqual(mapped(measurement,[['POINT',point,point+1]])[key],['POINT',point,point+1])
        throw=source.index("throw Error('unentered witness')")
        self.assertFalse(any(unit['start']==throw and f"statement-{unit['ordinal']}" in reached
                             for unit in measurement['units']))
        self.assertNotIn(source.index("throw Error('unentered witness')"),points)
        bad=dict(verified[0],points=[verified[0]['end']-verified[0]['start']])
        with self.assertRaisesRegex(ValueError,'escape'):
            callback_events([bad],source)
        with self.assertRaisesRegex(ValueError,'uniquely match'):
            callback_events(verified,source.replace('n+2','n+3'))

    def test_callback_preserves_evaluation_and_collection_error_ownership(self):
        repo=Path(__file__).resolve().parents[2]
        source = r'''const assert=require('node:assert/strict');
const {createRequire}=require('node:module');
const {createHash}=require('node:crypto');
const {readFileSync}=require('node:fs');
const req=createRequire(process.cwd()+'/package.json');
const helper=req('./tools/fixtures/storage/statement_callbacks.cjs');
const sha256=createHash('sha256').update(readFileSync(__filename)).digest('hex');
helper.begin([{absolute:__filename,path:'error-owners.cjs',sha256}]);
(async () => {
    const evaluationError=new Error('fixture evaluation failed');
    const collectionError=new Error('recorder resume failed');
    for (const [evaluationFault, collectionFault] of [[false,false],[true,false],[false,true],[true,true]]) {
        const listeners=new Map();
        const cdp={
            on:(name,handler)=>listeners.set(name,handler),
            send:async name=>{
                if (name==='Debugger.resume' && collectionFault) throw collectionError;
                return {};
            }
        };
        const rawPage={evaluate:async fn=>{
            if (collectionFault) listeners.get('Debugger.paused')({callFrames:[]});
            if (evaluationFault) throw evaluationError;
            return fn();
        }};
        const page=await helper.fixturePage({newPage:async()=>rawPage,newCDPSession:async()=>cdp});
        let result, error;
        try { result=await page.evaluate(() => 42); }
        catch (caught) { error=caught; }
        if (evaluationFault && collectionFault) {
            assert(error instanceof AggregateError);
            assert.deepEqual(error.errors,[evaluationError,collectionError]);
            assert.equal(error.cause,evaluationError);
        } else if (evaluationFault || collectionFault) {
            assert.equal(error,evaluationFault ? evaluationError : collectionError);
        } else {
            assert.equal(error,undefined);
            assert.equal(result,42);
        }
    }
})().catch(error=>{console.error(error);process.exitCode=1;});'''
        with TemporaryDirectory(prefix='dex-callback-error-owners-') as root:
            fixture=Path(root)/'error-owners.cjs'
            fixture.write_bytes(source.encode())
            run=subprocess.run(['node',str(fixture)],cwd=repo,capture_output=True,timeout=15)
        self.assertEqual(run.returncode,0,run.stderr.decode(errors='replace'))

    def test_cached_callback_points_require_a_unique_active_invocation(self):
        repo=Path(__file__).resolve().parents[2]
        program=r'''const assert=require('node:assert/strict');
const {createHash}=require('node:crypto');
const {readFileSync}=require('node:fs');
const {createRequire}=require('node:module');
const helper=createRequire(process.cwd()+'/package.json')('./tools/fixtures/storage/statement_callbacks.cjs');
const [first,second,unregistered]=process.argv.slice(2);
const observations=helper.begin([first,second].map((absolute,index)=>({
    absolute,path:'bound-'+index,sha256:createHash('sha256').update(readFileSync(absolute)).digest('hex')
})));
(async ()=>{
    for (const mode of ['overlap','overlap-settled','unregistered-after','unregistered-before','completed','unique']) {
        const listeners=new Map(), gates=[];
        const location={scriptId:'same-id',lineNumber:0,columnNumber:8};
        let scriptSource, resumed;
        const cdp={on:(name,fn)=>listeners.set(name,fn),send:async (name)=>{
            if (name==='Debugger.getScriptSource') return {scriptSource};
            if (name==='Debugger.getPossibleBreakpoints') return {locations:[location]};
            if (name==='Debugger.setBreakpoint') return {breakpointId:'bp',actualLocation:location};
            if (name==='Debugger.resume') resumed();
            return {};
        }};
        const rawPage={evaluate:fn=>new Promise(resolve=>{
            scriptSource=fn.toString();
            gates.push(()=>resolve(fn()));
        })};
        const page=await helper.fixturePage({newPage:async()=>rawPage,newCDPSession:async()=>cdp});
        const send=event=>new Promise(resolve=>{resumed=resolve;listeners.get('Debugger.paused')({
            callFrames:[{location}],...event
        });});
        const early=mode==='unregistered-before'?require(unregistered)(page):null;
        const firstGate=early?1:0;
        const one=require(first)(page);
        listeners.get('Debugger.scriptParsed')({scriptId:location.scriptId,url:'',executionContextAuxData:{isDefault:true}});
        await send({reason:'instrumentation',hitBreakpoints:[]});
        const two=mode.startsWith('overlap')?require(second)(page)
            : mode==='unregistered-after'?require(unregistered)(page):null;
        if (mode==='overlap-settled') {gates[1]();assert.equal(await two,42);}
        if (mode==='completed') {gates[firstGate]();assert.equal(await one,42);}
        await send({reason:'other',hitBreakpoints:['bp']});
        if (mode!=='completed') {gates[firstGate]();assert.equal(await one,42);}
        if (mode==='overlap'||mode==='unregistered-after') {gates[1]();assert.equal(await two,42);}
        if (early) {gates[0]();assert.equal(await early,42);}
        const found=observations();
        assert.equal(found['bound-1'].length,0,mode+' must not misattribute to the second owner');
        assert.equal(found['bound-0'].length,mode==='unique'?1:0,mode+' cached callback attribution');
    }
})().catch(error=>{console.error(error);process.exitCode=1;});'''
        with TemporaryDirectory(prefix='dex-callback-owner-lifetime-') as root:
            d=Path(root); runner=d/'control.cjs'; first,second,unregistered=(d/(label+'.cjs') for label in ('a','b','unregistered'))
            runner.write_bytes(program.encode())
            for path in (first,second,unregistered):
                path.write_bytes(b'module.exports = page => page.evaluate(() => { return 42; });\n')
            run=subprocess.run(['node',str(runner),str(first),str(second),str(unregistered)],cwd=repo,capture_output=True,timeout=15)
        self.assertEqual(run.returncode,0,run.stderr.decode(errors='replace'))

    def test_nested_await_call_points_do_not_credit_callback_bodies(self):
        source="async function open(app) { return await app.get(() => { forbidden(); }); }"
        parser=Path(os.environ['DEX_TEST_PARSER']).resolve()
        process=subprocess.run(['node',str(SENSOR),str(parser),PARSER_SHA],check=True,capture_output=True,
            input=canonical(dict(source=source,extension='.cjs',includeUnits=True)))
        measurement=StatementUnits._report('javascript',json.loads(process.stdout))
        owned=next(unit for unit in measurement['units'] if unit['kind']=='ReturnStatement')
        callback=next(unit for unit in measurement['units'] if unit['kind']=='ExpressionStatement')
        call,target=source.index('get('),source.index('forbidden')
        self.assertEqual(set(mapped(measurement,[['POINT',call,call+1]])),{f"statement-{owned['ordinal']}"})
        self.assertEqual(set(mapped(measurement,[['POINT',target,target+1]])),{f"statement-{callback['ordinal']}"})

    def test_utf16_checkout_offset_conversion(self):
        self.assertEqual(convert_ranges([['BLOCK',5,8]],'😀\r\nx();','😀\nx();'),[('BLOCK',4,7)])
        edges = [['ENTRY',0,2], ['BLOCK',0,3], ['BLOCK',3,5], ['BLOCK',4,5]]
        self.assertEqual(convert_ranges(edges,'ab\r\nx','ab\nx'),[('BLOCK',3,4),('ENTRY',0,2)])
        with self.assertRaisesRegex(ValueError,'text differs'):
            convert_ranges([['BLOCK',0,3]],'wrong','right')

    def test_js_branch_witness_requires_exact_immediate_statement(self):
        source = 'if (ready) { run(); function declared() { nested(); } } else { other(); }'
        parser=Path(os.environ['DEX_TEST_PARSER']).resolve()
        request=canonical(dict(source=source,extension='.cjs',includeUnits=True))
        sensor=subprocess.run(['node',str(SENSOR),str(parser),PARSER_SHA],check=True,capture_output=True,input=request)
        measurement=StatementUnits._report('javascript',json.loads(sensor.stdout))
        branch=next(row for row in measurement['units'] if row['kind']=='IfStatement')
        target=f"statement-{branch['ordinal']}"
        start=source.index('run();')
        self.assertIn(target,mapped(measurement,[['BLOCK',start,start+len('run();')]]))
        self.assertIn(target,mapped(measurement,[['POINT',start,start+1]]))
        with self.assertRaisesRegex(ValueError,'Invalid V8 execution range'):
            mapped(measurement,[['POINT',start,start+2]])
        self.assertNotIn(target,mapped(measurement,[['BLOCK',start,start+len('run()')]]))
        nested=source.index('nested();')
        self.assertNotIn(target,mapped(measurement,[['BLOCK',nested,nested+len('nested();')]]))


if __name__=='__main__':
    unittest.main()
