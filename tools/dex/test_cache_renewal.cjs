'use strict';
// Bounded regression for the pinned Wikipedia cache renewal; no browser/network.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const crypto = require('node:crypto');
const {measure} = require('./flow_sensor.cjs');
const original = fs.readFileSync(process.argv[2], 'utf8');
const candidate = fs.readFileSync(process.argv[3], 'utf8');
const parserPath = process.argv[4];
const parserHash = 'fdb08546776ec6228b03e8d02b40d4ab3255bae5f401adba7ff5dad927ac5c9c';
assert.equal(crypto.createHash('sha256').update(fs.readFileSync(parserPath)).digest('hex'), parserHash);
const parser = require(parserPath);
assert.equal(parser.version, '8.15.0');
const title = 'Example';
const entry = {name:'entry'};
const results = {resultA:{name:'result'}};
const time = '2020-01-01T00:00:00.000Z';
const warn = ['toast','No cached data. Search within this entry to populate cache.','warning'];
const init = ['init'];
const combined = {title,lastUpdate:time,mainEntry:entry,...results};
function store(main, searchResults, root) {
    const s={entryResults:{[title]:{lastUpdate:time}}};
    if(main !== undefined)s.entryResults[title].main=main;
    if(searchResults !== undefined)s.entryResults[title].searchResults=searchResults;
    if(root !== undefined)s[title]=root;
    return s;
}
function run(source, scenario) {
    const calls=[];
    const state=JSON.parse(JSON.stringify(scenario.store || {}));
    const core={wikiCacheStore:state,init(){calls.push(init);}};
    const ui={displayCachedData(data,label){calls.push(['display',data,label]);},showToast(msg,level){calls.push(['toast',msg,level]);}};
    const sandbox={window:{},CacheCore:core,CacheUI:ui,Date:class {toISOString(){return time;}}};
    if(!scenario.noCore)sandbox.window.CacheCore=core;
    if(!scenario.noUI)sandbox.window.CacheUI=ui;
    vm.createContext(sandbox);
    new vm.Script(source).runInContext(sandbox,{timeout:1000});
    const method=scenario.method||'viewWikiCachedData';
    sandbox.args=scenario.args||[title];
    const returned=new vm.Script(`window.CWView.${method}(...args)`).runInContext(sandbox,{timeout:1000});
    return JSON.parse(JSON.stringify({calls,state,returnsUndefined:returned===undefined,methods:Object.keys(sandbox.window.CWView)}));
}
const cases=[
    ['entry only',{store:store(entry)},[init,['display',entry,title]]],
    ['results only',{store:store(undefined,results)},[init,['display',results,title+' Search Results']]],
    ['combined',{store:store(entry,results)},[init,['display',combined,title+' (Entry & Results)']]],
    ['missing',{store:{}},[init,warn]],
    ['empty results',{store:store(entry,{})},[init,['display',entry,title]]],
    ['empty main and results',{store:store(undefined,{})},[init,warn]],
    ['legacy root',{store:{[title]:entry}},[init,['display',entry,title]]],
    ['legacy root and results',{store:store(undefined,results,entry)},[init,['display',combined,title+' (Entry & Results)']]],
    ['main preferred over legacy',{store:store(entry,undefined,{name:'old'})},[init,['display',entry,title]]],
    ['no UI',{store:store(entry,results),noUI:true},[init]],
    ['no window core',{store:store(entry),noCore:true},[['display',entry,title]]],
    ['clear success',{method:'notifyCacheClear',args:[title,true]},[['toast','Cache for "Example" cleared!','success']]],
    ['clear failure',{method:'notifyCacheClear',args:[title,false]},[['toast','No cache found for "Example"','warning']]],
    ['clear all success',{method:'notifyClearAll',args:[true]},[['toast','All Wikipedia caches cleared successfully!','success']]],
    ['clear all failure',{method:'notifyClearAll',args:[false]},[['toast','No Wikipedia entries found to clear.','warning']]],
    ['clear no UI',{method:'notifyCacheClear',args:[title,true],noUI:true},[]],
    ['clear all no UI',{method:'notifyClearAll',args:[true],noUI:true},[]]
];
const methods=['viewWikiCachedData','notifyCacheClear','notifyClearAll'];
for(const [name,scenario,expected] of cases){
    const a=run(original,scenario), b=run(candidate,scenario);
    assert.deepEqual(a.calls,expected,name+' baseline expectations');
    assert.deepEqual(a.methods,methods,name+' public methods');
    assert.deepEqual(a.state,scenario.store||{},name+' baseline state');
    assert.equal(a.returnsUndefined,true,name+' baseline return');
    assert.deepEqual(b,a,name+' equivalence');
}
// Demonstrate sensitivity to a meaningful live-code regression.
const mutant=candidate.replace('CacheUI.displayCachedData(entryData, title);','CacheUI.displayCachedData(entryData, "wrong");');
assert.notEqual(mutant,candidate);
assert.notDeepEqual(run(mutant,cases[0][1]),run(original,cases[0][1]));
const before=measure(parser,original,'.js'),after=measure(parser,candidate,'.js');
assert.equal(before.state,'MEASURED');assert.equal(before.sites,32);assert.equal(before.witnesses.length,2);
assert.equal(after.state,'MEASURED');assert.equal(after.witnesses.length,0);
console.log(JSON.stringify({status:'DEX04H_CACHE_BEHAVIOR_PASS',cases:cases.length,negativeControl:'PASS',before,after}));
