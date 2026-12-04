'use strict';
const {createHash}=require('node:crypto');
const digest=source=>createHash('sha256').update(source,'utf8').digest('hex');

function eligibleScript(event,binding,responses) {
    return !!binding && responses.has(event.url) && !event.hasSourceURL && !event.sourceMapURL
        && !event.isLiveEdit && event.startLine===0 && event.startColumn===0
        && event.executionContextAuxData?.isDefault===true;
}

function rangesFor(functions,length) {
    const rows=[];
    const valid=range=>range && Number.isSafeInteger(range.startOffset) && Number.isSafeInteger(range.endOffset)
        && range.count>0 && 0<=range.startOffset && range.startOffset<range.endOffset && range.endOffset<=length;
    for (const fn of functions) {
        if (!fn.isBlockCoverage) continue;
        const [entry,...blocks]=fn.ranges;
        if (fn.functionName && valid(entry)) rows.push(['ENTRY',entry.startOffset,entry.endOffset]);
        for (const block of blocks) {
            if (valid(block) && !blocks.some(hole=>hole.count===0 && hole.startOffset<=block.startOffset
                && block.startOffset<hole.endOffset)) rows.push(['BLOCK',block.startOffset,block.endOffset]);
        }
    }
    return rows;
}

function scriptIdentity(value, versionedFile) {
    let url;
    try { url=new URL(value); } catch (_) { return null; }
    if (versionedFile && url.protocol==='file:') {
        url.search='';
        url.hash='';
    }
    return url.href;
}

async function attach(context,page,origin,bindings,{versionedFile=false,statementPoints=false}={}) {
    const allowed=new Map(Object.entries(bindings).map(([route,row])=>[scriptIdentity(new URL(route,origin),versionedFile),row]));
    const responses=new Set(),parsed=new Map();
    const visit=response=>{
        if (response.ok() && response.request().resourceType()==='script' && allowed.has(scriptIdentity(response.url(),versionedFile))) responses.add(response.url());
    };
    page.on('response',visit);
    const cdp=await context.newCDPSession(page);
    cdp.on('Debugger.scriptParsed',event=>{
        if (event.url && allowed.has(scriptIdentity(event.url,versionedFile))) parsed.set(event.scriptId,event);
    });
    await cdp.send('Debugger.enable');
    await cdp.send('Profiler.enable');
    await cdp.send('Profiler.startPreciseCoverage',{callCount:true,detailed:true});
    const points=statementPoints ? await require('./statement_points.cjs').exactStatementPoints(cdp,id=>{
        const event=parsed.get(id);
        return event && !event.hasSourceURL && !event.sourceMapURL && !event.isLiveEdit && !event.startLine &&
            !event.startColumn && event.executionContextAuxData?.isDefault===true
            ? allowed.get(scriptIdentity(event.url,versionedFile)) : undefined;
    }) : null;
    return async label=>{
        const {result}=await cdp.send('Profiler.takePreciseCoverage');
        const rows=[];
        let unmatched=0;
        for (const script of result) {
            const event=parsed.get(script.scriptId), binding=event && allowed.get(scriptIdentity(event.url,versionedFile));
            if (!event || !eligibleScript(event,binding,responses)) { unmatched++; continue; }
            const {scriptSource}=await cdp.send('Debugger.getScriptSource',{scriptId:script.scriptId});
            if (digest(scriptSource)!==binding.sha256) { unmatched++; continue; }
            const ranges=rangesFor(script.functions,scriptSource.length);
            if (points) ranges.push(...await points(script.scriptId));
            rows.push({path:binding.path,route:new URL(event.url).pathname,sha256:binding.sha256,ranges});
        }
        // Each phase owns its responses and counters. A reload must establish a new response.
        responses.clear();
        return {label,unmatched,rows};
    };
}

module.exports={attach,eligibleScript,rangesFor};
