'use strict';

const {createHash}=require('node:crypto');
const {readFileSync}=require('node:fs');
const {resolve}=require('node:path');
const {exactStatementPoints}=require('./statement_points.cjs');

const sha = text=>createHash('sha256').update(text,'utf8').digest('hex');
let fixture;

function begin(source) {
    const text=readFileSync(source.absolute,'utf8').replace(/^\uFEFF/,'');
    if (sha(text)!==source.sha256) throw Error('Callback fixture source changed');
    fixture={path:source.path,absolute:resolve(source.absolute),text,observed:new Map()};
    return ()=>[...fixture.observed.values()].filter(entry=>entry.points.size).map(entry=>({
        start:entry.start,end:entry.end,sha256:entry.sha256,points:[...entry.points].sort((a,b)=>a-b)
    })).sort((a,b)=>a.start-b.start);
}

function sourceSpan(text,callback,call,absolute) {
    const start=text.indexOf(callback);
    if (start<0 || text.indexOf(callback,start+1)!==-1) return null;
    if (!call || resolve(call[1])!==absolute) return null;
    const before=text.slice(0,start).split(/\r\n|[\r\n\u2028\u2029]/);
    if (before.length!==Number(call[2]) || !/\.evaluate\([ \t]*$/.test(before.at(-1))) return null;
    return {start,end:start+callback.length,sha256:sha(callback),points:new Set()};
}

function eligible(event) {
    return event && event.url==='' && !event.hasSourceURL && !event.sourceMapURL &&
        !event.isLiveEdit && !event.startLine && !event.startColumn &&
        event.executionContextAuxData?.isDefault===true;
}

async function fixturePage(context) {
    const page=await context.newPage();
    if (!fixture) return page;

    const {text,path,absolute,observed}=fixture;
    const pending=new Map(), scripts=new Map(), bindings=new Map();
    const cdp=await context.newCDPSession(page);
    cdp.on('Debugger.scriptParsed',event=>{ if (eligible(event)) scripts.set(event.scriptId,event); });
    await cdp.send('Debugger.enable');

    const collect=await exactStatementPoints(cdp,async id=>{
        if (bindings.has(id)) return bindings.get(id);
        const event=scripts.get(id);
        if (!event || !pending.size) return null;
        const {scriptSource}=await cdp.send('Debugger.getScriptSource',{scriptId:id});
        const wrapped=scriptSource.startsWith('(') && scriptSource.endsWith(')');
        const shift=wrapped ? 1 : 0;
        const callback=pending.get(scriptSource) || (wrapped && pending.get(scriptSource.slice(1,-1)));
        if (!callback) return null;
        const binding={path,sha256:sha(scriptSource),callback,shift};
        if (pending.has(scriptSource)) binding.shift=0;
        bindings.set(id,binding);
        return binding;
    },null,(binding,offset)=>{
        const {callback,shift}=binding;
        const relative=offset-shift;
        if (relative>=0 && relative<callback.end-callback.start) callback.points.add(relative);
    });

    const evaluate=page.evaluate.bind(page);
    page.evaluate=async (fn,arg)=>{
        if (typeof fn!=='function') return evaluate(fn,arg);
        const callback=Function.prototype.toString.call(fn);
        const frame={};
        Error.captureStackTrace(frame,page.evaluate);
        const site=frame.stack.split('\n')[1] || '';
        const call=site.match(/^\s*at .+? \((.+):(\d+):(\d+)\)$/) ||
            site.match(/^\s*at (?:async )?(.+):(\d+):(\d+)$/);
        const span=sourceSpan(text,callback,call,absolute);
        if (!span) return evaluate(fn,arg);
        const found=observed.get(span.start) || span;
        observed.set(found.start,found);
        pending.set(callback,found);
        try { return await evaluate(fn,arg); }
        finally {
            pending.delete(callback);
            await collect();
        }
    };
    return page;
}

module.exports={begin,fixturePage};
