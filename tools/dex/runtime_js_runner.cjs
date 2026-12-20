'use strict';

// Measure a registered fixture under Node's in-process Inspector.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const crypto = require('node:crypto');
const inspector = require('node:inspector');
const {fileURLToPath,pathToFileURL} = require('node:url');
const {Worker,isMainThread,parentPort,workerData}=require('node:worker_threads');

const sha = text=>crypto.createHash('sha256').update(text).digest('hex');
const transport=session=>(method,params={})=>new Promise((resolve,reject)=>
    session.post(method,params,(error,data)=>error?reject(error):resolve(data)));

function exactFiles(rows) {
    return new Map(rows.map(row=>[fs.realpathSync(row.absolute),row]));
}

async function pointWorker() {
    parentPort.ref();
    const {exactStatementPoints}=require('../fixtures/storage/statement_points.cjs');
    const session=new inspector.Session();
    session.connectToMainThread();
    const expected=exactFiles(workerData);
    const virtual=new Map(workerData.filter(row=>row.virtualName).map(row=>[row.virtualName,row]));
    const scripts=new Map();
    session.on('Debugger.scriptParsed',({params})=>{
        if (params.sourceMapURL || params.hasSourceURL || params.isLiveEdit || params.startLine ||
            params.startColumn) return;
        const row=params.url.startsWith('file:') ? expected.get(fileURLToPath(params.url)) : virtual.get(params.url);
        if (row) scripts.set(params.scriptId,row);
    });
    const send=transport(session);
    await send('Debugger.enable');
    const collect=await exactStatementPoints({
        send,on:(event,handler)=>session.on(event,({params})=>handler(params))
    },id=>scripts.get(id),workerData.flatMap(row=>{
        const urls=[pathToFileURL(row.absolute).href];
        if (row.virtualName) urls.push(row.virtualName);
        return urls.map(url=>({path:row.path,url,points:row.pointLocations || []}));
    }));
    parentPort.once('message',async ()=>{
        try {
            const rows=await Promise.all([...scripts].map(async ([id,source])=>({
                path:source.path,ranges:await collect(id)
            })));
            parentPort.postMessage({rows});
        } catch (error) {
            parentPort.postMessage({error:error.message});
        } finally {
            session.disconnect();
            parentPort.close();
        }
    });
    parentPort.postMessage({ready:true});
}

function workerMessage(worker) {
    return new Promise((resolve,reject)=>{
        const onExit=code=>reject(Error('Statement point recorder exited early ('+code+')'));
        const onMessage=message=>{
            worker.off('exit',onExit);
            if (message.error) reject(Error(message.error));
            else resolve(message);
        };
        worker.once('exit',onExit);
        worker.once('message',onMessage);
    });
}

async function main() {
    const spec = JSON.parse(fs.readFileSync(process.argv[2],'utf8'));
    const session = new inspector.Session();
    session.connect();
    const send = transport(session);
    const expected = exactFiles(spec.sources);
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
    const worker=spec.statementPoints===true ? new Worker(__filename,{workerData:spec.sources}) : null;
    if (worker) {
        assert.equal((await workerMessage(worker)).ready,true,'Statement point recorder did not start');
        worker.unref();
    }
    const callbackPaths=spec.pageCallbackPaths || (spec.pageCallbackPath ? [spec.pageCallbackPath] : []);
    const pageCallbacks=callbackPaths.length ? require('../fixtures/storage/statement_callbacks.cjs').begin(
        callbackPaths.map(path=>spec.sources.find(row=>row.path===path))) : null;
    process.once('beforeExit',async ()=>{
        try {
            if ((process.exitCode || 0)!==(spec.expectedExitCode || 0)) return;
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
            if (worker) {
                worker.ref();
                const result=workerMessage(worker);
                worker.postMessage('collect');
                rows.push(...(await result).rows);
            }
            const byPath=pageCallbacks?.();
            fs.writeFileSync(spec.out,JSON.stringify({node:process.version,v8:process.versions.v8,
                statementPoints:!!worker,rows,pageCallbacksByPath:byPath,
                pageCallbacks:byPath?.[spec.pageCallbackPath]}),{flag:'wx'});
        } catch (error) {
            console.error('DEX_RUNTIME_INSPECTOR_FAILED '+error.message);
            process.exitCode=1;
        } finally {
            if (worker) await worker.terminate();
            session.disconnect();
        }
    });
    assert.equal(require.resolve(spec.fixture),spec.fixture,'Unexpected fixture entry point');
    require(spec.fixture);
}

(isMainThread ? main() : pointWorker()).catch(error=>{
    console.error('DEX_RUNTIME_INSPECTOR_FAILED '+error.message);
    process.exitCode=1;
    if (!isMainThread) parentPort.close();
});
