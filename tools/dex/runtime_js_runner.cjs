'use strict';

// Measure a registered fixture under Node's in-process Inspector.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const crypto = require('node:crypto');
const inspector = require('node:inspector');
const {fileURLToPath} = require('node:url');

const sha = text=>crypto.createHash('sha256').update(text).digest('hex');

async function main() {
    const spec = JSON.parse(fs.readFileSync(process.argv[2],'utf8'));
    const session = new inspector.Session();
    session.connect();
    const send = (method,params={})=>new Promise((resolve,reject)=>
        session.post(method,params,(error,data)=>error?reject(error):resolve(data)));
    const expected = new Map(spec.sources.map(row=>[fs.realpathSync(row.absolute),row]));
    const fragmentNames = new Map(spec.sources.filter(row=>row.virtualName).map(row=>[row.virtualName,row]));
    const scripts = new Map();
    session.on('Debugger.scriptParsed',({params})=>{
        if (params.sourceMapURL || params.hasSourceURL || params.isLiveEdit || params.startLine || params.startColumn) return;
        // Compare paths first. An eval or sourceURL alias must not supply a witness.
        const row = params.url.startsWith('file:') ? expected.get(fileURLToPath(params.url)) : fragmentNames.get(params.url);
        if (row) scripts.set(params.scriptId,row);
    });
    await send('Debugger.enable');
    await send('Profiler.enable');
    await send('Profiler.startPreciseCoverage',{callCount:true,detailed:true});
    process.once('beforeExit',async ()=>{
        try {
            if (process.exitCode) return;
            const {result} = await send('Profiler.takePreciseCoverage');
            const rows = [];
            for (const script of result) {
                const matched = scripts.get(script.scriptId);
                if (!matched) continue;
                const {scriptSource} = await send('Debugger.getScriptSource',{scriptId:script.scriptId});
                if (sha(scriptSource)!==matched.sha256) continue;
                const ranges = [];
                for (const fn of script.functions.filter(fn=>fn.isBlockCoverage)) {
                    const [body,...blocks] = fn.ranges;
                    if (fn.functionName && body?.count>0) ranges.push(['ENTRY',body.startOffset,body.endOffset]);
                    for (const range of blocks) {
                        if (range.count>0) ranges.push(['BLOCK',range.startOffset,range.endOffset]);
                    }
                }
                rows.push({path:matched.path,ranges});
            }
            fs.writeFileSync(spec.out,JSON.stringify({node:process.version,v8:process.versions.v8,rows}),{flag:'wx'});
        } catch (error) {
            console.error('DEX_RUNTIME_INSPECTOR_FAILED '+error.message);
            process.exitCode=1;
        } finally {
            session.disconnect();
        }
    });
    assert.equal(require.resolve(spec.fixture),spec.fixture,'Unexpected fixture entry point');
    require(spec.fixture);
}

main().catch(error=>{
    console.error('DEX_RUNTIME_INSPECTOR_FAILED '+error.message);
    process.exitCode=1;
});
