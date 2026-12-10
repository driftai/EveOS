'use strict';

const {createHash}=require('node:crypto');
const {readFileSync}=require('node:fs');
const {resolve}=require('node:path');
const {exactStatementPoints}=require('./statement_points.cjs');

const sha = text=>createHash('sha256').update(text,'utf8').digest('hex');
const fixtures = new Map();

function begin(sources) {
    for (const source of sources) {
        const absolute=resolve(source.absolute);
        const text=readFileSync(absolute,'utf8').replace(/^\uFEFF/,'');
        if (sha(text)!==source.sha256 || fixtures.has(absolute)) throw Error('Invalid callback fixture source');
        fixtures.set(absolute,{path:source.path,text,observed:new Map()});
    }
    return ()=>Object.fromEntries([...fixtures.values()].map(({path,observed})=>[
        path,[...observed.values()].filter(entry=>entry.points.size).map(entry=>({
            start:entry.start,end:entry.end,sha256:entry.sha256,points:[...entry.points].sort((a,b)=>a-b)
        })).sort((a,b)=>a.start-b.start)
    ]));
}

function sourceSpan(text,callback,line) {
    const start=text.indexOf(callback);
    if (start<0 || text.indexOf(callback,start+1)!==-1) return null;
    const before=text.slice(0,start).split(/\r\n|[\r\n\u2028\u2029]/);
    if (before.length!==line || !/\.evaluate\([ \t]*$/.test(before.at(-1))) return null;
    return {start,end:start+callback.length,sha256:sha(callback),points:new Set()};
}

function eligible(event) {
    return event && event.url==='' && !event.hasSourceURL && !event.sourceMapURL &&
        !event.isLiveEdit && !event.startLine && !event.startColumn &&
        event.executionContextAuxData?.isDefault===true;
}

async function fixturePage(context) {
    const page=await context.newPage();
    if (!fixtures.size) return page;
    const pending=new Map(), scripts=new Map(), bindings=new Map();
    const cdp=await context.newCDPSession(page);
    cdp.on('Debugger.scriptParsed',event=>{ if (eligible(event)) scripts.set(event.scriptId,event); });
    await cdp.send('Debugger.enable');

    const ownsActiveInvocation = binding => {
        const active=pending.get(binding.text);
        return active?.length===1 && active[0]===binding.invocation && !binding.invocation.ambiguous;
    };
    const collect=await exactStatementPoints(cdp,async id=>{
        if (bindings.has(id)) {
            const cached=bindings.get(id);
            return ownsActiveInvocation(cached) ? cached : null;
        }
        const event=scripts.get(id);
        if (!event || !pending.size) return null;
        const {scriptSource}=await cdp.send('Debugger.getScriptSource',{scriptId:id});
        const wrapped=scriptSource.startsWith('(') && scriptSource.endsWith(')');
        const direct=pending.get(scriptSource);
        const matches=direct || (wrapped && pending.get(scriptSource.slice(1,-1)));
        if (matches?.length!==1 || matches[0].ambiguous || !matches[0].callback) return null;
        const [invocation]=matches;
        const {path,callback}=invocation;
        const binding={path,sha256:sha(scriptSource),callback,invocation,
            text:direct?scriptSource:scriptSource.slice(1,-1),shift:direct?0:1};
        bindings.set(id,binding);
        return binding;
    },null,(binding,offset)=>{
        if (!ownsActiveInvocation(binding)) return;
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
        const fixture=call && fixtures.get(resolve(call[1]));
        const span=fixture && sourceSpan(fixture.text,callback,Number(call[2]));
        const found=span && (fixture.observed.get(span.start) || span);
        if (found) fixture.observed.set(found.start,found);
        const peers=pending.get(callback) || [];
        // Unattributable callers cannot earn evidence, but can make identical text ambiguous.
        const invocation={path:fixture?.path,callback:found,ambiguous:peers.length!==0};
        // A delayed debugger event must not become attributable when overlap ends.
        for (const peer of peers) peer.ambiguous=true;
        pending.set(callback,[...peers,invocation]);
        let evaluationFailed=false, evaluationError;
        try { return await evaluate(fn,arg); }
        catch (error) {
            evaluationFailed=true;
            evaluationError=error;
            throw error;
        } finally {
            const remaining=pending.get(callback).filter(entry=>entry!==invocation);
            if (remaining.length) pending.set(callback,remaining);
            else pending.delete(callback);
            if (found) {
                try { await collect(); }
                catch (error) {
                    if (!evaluationFailed) throw error;
                    throw new AggregateError([evaluationError,error],
                        'Fixture evaluation and statement collection both failed',{cause:evaluationError});
                }
            }
        }
    };
    return page;
}

module.exports={begin,fixturePage};
