'use strict';

const assert=require('node:assert/strict');
const {createHash}=require('node:crypto');
const {exactStatementPoints}=require('./statement_points.cjs');

const location={scriptId:'fixture-script',lineNumber:0,columnNumber:0};
const source='a';
const digest=createHash('sha256').update(source).digest('hex');
const binding={path:'fixture.js',sha256:digest};
const points=[{path:'fixture.js',url:'fixture.js',points:[[0,0]]}];

function protocol({loc=location,relocate=false,oversized=false,resumeError=false}={}) {
    let listener;
    const removed=[];
    return {
        removed,
        on(_,callback) { listener=callback; },
        pause(reason='instrumentation',hitBreakpoints=[]) { listener({reason,hitBreakpoints,callFrames:[{location:loc}]}); },
        async send(method) {
            if (method==='Debugger.getScriptSource') return {scriptSource:source};
            if (method==='Debugger.getPossibleBreakpoints') return {locations:Array(oversized?4097:1).fill(loc)};
            if (method==='Debugger.setBreakpoint') return {
                actualLocation:relocate?{...loc,columnNumber:1}:loc,breakpointId:'probe'};
            if (method==='Debugger.setBreakpointByUrl') return {breakpointId:'probe'};
            if (method==='Debugger.removeBreakpoint') removed.push('probe');
            if (method==='Debugger.resume' && resumeError) throw Error('Fixture debugger resume failed');
            return {};
        }
    };
}

async function verifyStatementProtocol() {
    const reached=protocol();
    let collect=await exactStatementPoints(reached,()=>binding,points);
    reached.pause('other',['probe']);
    reached.pause('other',['probe']);
    assert.deepEqual(await collect(location.scriptId),[['POINT',0,1]]);
    assert.deepEqual(reached.removed,['probe']);

    const relocated=protocol({relocate:true});
    collect=await exactStatementPoints(relocated,()=>binding);
    relocated.pause();
    relocated.pause('other',['probe']);
    assert.deepEqual(await collect(location.scriptId),[]);
    assert.deepEqual(relocated.removed,['probe']);

    const oversized=protocol({oversized:true});
    collect=await exactStatementPoints(oversized,()=>binding);
    oversized.pause();
    oversized.pause('other',['probe']);
    await assert.rejects(collect(location.scriptId),/point budget exceeded/);
    await assert.rejects(exactStatementPoints(protocol(),()=>binding,[{...points[0],points:Array(4097).fill([0,0])}]),
        /point budget exceeded/);

    const wrongBytes=protocol();
    collect=await exactStatementPoints(wrongBytes,()=>({...binding,sha256:'0'.repeat(64)}),points);
    wrongBytes.pause('other',['probe']);
    assert.deepEqual(await collect(location.scriptId),[]);

    const invalidOffset=protocol({loc:{...location,columnNumber:4}});
    collect=await exactStatementPoints(invalidOffset,()=>binding,[{...points[0],points:[[0,4]]}]);
    invalidOffset.pause('other',['probe']);
    assert.deepEqual(await collect(location.scriptId),[]);

    const failedResume=protocol({resumeError:true});
    collect=await exactStatementPoints(failedResume,()=>binding,points);
    failedResume.pause('other',['probe']);
    await assert.rejects(collect(location.scriptId),/resume failed/);
    return {exactPointRecordedOnce:true,relocatedRefused:true,pointBudgetsHeld:true,wrongBytesRefused:true,
        invalidOffsetRefused:true,resumeFailurePreserved:true};
}

module.exports={verifyStatementProtocol};
