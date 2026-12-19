'use strict';

const {createHash}=require('node:crypto');
const MAX_BREAKPOINTS=4096;

function lineStarts(text) {
    const offsets=[0];
    for (const end of text.matchAll(/\r\n|[\r\n\u2028\u2029]/g)) offsets.push(end.index+end[0].length);
    return offsets;
}

function coordinate(location) {
    return [location.lineNumber,location.columnNumber ?? 0].join(':');
}

// Only engine locations in exact, registered script bytes can become witnesses.
async function exactStatementPoints(cdp, sourceBinding, urlTargets=null, onPoint=null) {
    const configured=new Set(), armed=new Map(), reached=new Map(), verified=new Map();
    let pending=Promise.resolve(), fault;

    async function sourcePositions(scriptId,binding) {
        if (!verified.has(scriptId)) {
            const {scriptSource}=await cdp.send('Debugger.getScriptSource',{scriptId});
            verified.set(scriptId,createHash('sha256').update(scriptSource,'utf8').digest('hex')===binding.sha256
                ? {length:scriptSource.length,starts:lineStarts(scriptSource)} : null);
        }
        return verified.get(scriptId);
    }

    async function arm(location, binding) {
        const {scriptId}=location;
        configured.add(scriptId);
        if (!await sourcePositions(scriptId,binding)) return;
        const {locations}=await cdp.send('Debugger.getPossibleBreakpoints',{
            start:{scriptId,lineNumber:0,columnNumber:0}});
        if (locations.length>MAX_BREAKPOINTS) throw Error('Statement point budget exceeded for '+binding.path);
        for (const candidate of locations) {
            const {actualLocation,breakpointId}=await cdp.send('Debugger.setBreakpoint',{location:candidate});
            if (actualLocation.scriptId===scriptId && coordinate(actualLocation)===coordinate(candidate))
                armed.set(breakpointId,{location:candidate,path:binding.path});
            else await cdp.send('Debugger.removeBreakpoint',{breakpointId});
        }
    }

    async function observe(event) {
        try {
            if (fault) return;
            const location=event.callFrames[0]?.location;
            if (!location) return;
            const binding=await sourceBinding(location.scriptId);
            if (!binding) return;
            const {scriptId}=location;
            if (!urlTargets && event.reason==='instrumentation' && !configured.has(scriptId)) await arm(location,binding);
            for (const breakpointId of event.hitBreakpoints || []) {
                const expected=armed.get(breakpointId);
                if (!expected || expected.path!==binding.path ||
                    (expected.location.scriptId && expected.location.scriptId!==scriptId) ||
                    coordinate(expected.location)!==coordinate(location)) continue;
                const source=await sourcePositions(scriptId,binding);
                if (!source) continue;
                const offset=source.starts[location.lineNumber]+(location.columnNumber ?? 0);
                if (!Number.isSafeInteger(offset) || offset>=source.length) continue;
                if (!reached.has(scriptId)) reached.set(scriptId,new Set());
                reached.get(scriptId).add(offset);
                onPoint?.(binding,offset);
                armed.delete(breakpointId);
                await cdp.send('Debugger.removeBreakpoint',{breakpointId});
            }
        } catch (error) {
            fault=error;
        } finally {
            try { await cdp.send('Debugger.resume'); }
            catch (error) { fault ??= error; }
        }
    }

    cdp.on('Debugger.paused',event=>{ pending=pending.then(()=>observe(event)); });
    if (urlTargets) {
        for (const {path,url,points} of urlTargets) {
            if (points.length>MAX_BREAKPOINTS) throw Error('Statement point budget exceeded for '+path);
            for (const [lineNumber,columnNumber] of points) {
                const {breakpointId}=await cdp.send('Debugger.setBreakpointByUrl',{url,lineNumber,columnNumber});
                armed.set(breakpointId,{location:{lineNumber,columnNumber},path});
            }
        }
    } else await cdp.send('Debugger.setInstrumentationBreakpoint',{instrumentation:'beforeScriptExecution'});
    return async scriptId=>{
        await pending;
        if (fault) throw fault;
        const offsets=reached.get(scriptId) || [];
        reached.delete(scriptId);
        return [...offsets].sort((a,b)=>a-b).map(start=>['POINT',start,start+1]);
    };
}

module.exports={exactStatementPoints};
