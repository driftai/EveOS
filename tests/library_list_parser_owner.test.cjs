'use strict';
const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const root = path.join(__dirname, '..');
const read = p => fs.readFileSync(path.join(root,p),'utf8');
const base = 'js/modules/features/library/';
const owner = base+'library-ui.shared.js';
const consumers = [base+'entry-manager.form.js',base+'search-filters.helpers.js',base+'options-updaters.js',base+'entries-renderer.helpers.js',base+'stats/stats-calc.shared.core.js','js/modules/modals/logic/link-form.shared.data.js'];
const plain = v => JSON.parse(JSON.stringify(v));
function fixture(withOwner=true) {
    const fields = new Map();
    const entries = [{id:'1',title:'One',author:'Writer',artist:'Ink, ink',genre:'Action, action, Drama',tags:['Red, blue','BLUE'],chapter:1}, {id:'2',title:'Two',genre:'Mystery',tags:['Green'],chapter:2}];
    const select = {innerHTML:'',children:[],appendChild(x){this.children.push(x);}};
    const lib = {dataType:'graphicNovels',entries};
    const State = {getCategoryLibrary:()=>lib};
    const ctx = vm.createContext({window:{EveLibrary:{State}},config:{},document:{getElementById:id=>fields.get(id)||null,createElement:()=>({})}});
    const run = p => vm.runInContext(read(p),ctx,{filename:p});
    const L=ctx.window.EveLibrary;
    if(withOwner)run(owner);
    run(consumers[0]);run(consumers[1]);run(base+'search-filters.pipeline.js');run(consumers[2]);run(consumers[3]);run(consumers[4]);run(consumers[5]);
    const form=L.EntryManagerModules.createFormHelpers({State});
    const render=L.Modules.createEntriesRendererHelpers();
    const stats=L.StatsCalcSharedModules.createCore();
    const modal=ctx.window.EveLinkForm;
    const search=L.SearchModules.helpers;
    return {ctx,L,form,render,stats,modal,search,fields,select,entries,run};
}
const vectors = [ [undefined,[]],[null,[]],[false,[]],[0,[]],['',[]],[' , , ',[]],['A, a, B, b',['A','B']],[' a , B , A, C ',['a','B','C']],['A,,B,',['A','B']],['A;B / C',['A;B / C']],['"A,B",C',['"A','B"','C']],[['A,B','a','C'],['A','B','C']],[[' A ',false,0,null],['A','false','0']],[true,['true']],[123,['123']] ];
test('historical CSV vectors and distinct array normalizers',()=>{
    const f=fixture();
    for(const [input,expected] of vectors){
        for(const fn of [f.L.UIShared.parseUniqueCsvList,f.form.parseUniqueCsvList,f.search.parseUniqueCsvList,f.stats.parseUniqueCsvList,f.modal.parseUniqueCsvList])assert.deepEqual(plain(fn(input)),expected);
        if(!Array.isArray(input))assert.deepEqual(plain(f.render.toUniqueList(input)),expected);
    }
    const array=[' A,B ','a,b',' C ',false,0,null];
    for(const fn of [f.render.toUniqueList,f.stats.toList,f.modal.normalizeSourceList])assert.deepEqual(plain(fn(array)),['A,B','C']);
    assert.equal(f.L.UIShared.normalizeListForInput(array),'A,B, C');
    assert.equal(f.form.normalizeCommaSeparatedValue('A,a,B'),'A, B');
    assert.equal(f.modal.normalizeCommaSeparatedValue('A,a,B'),'A, B');
    assert.equal(f.modal.normalizeEntryListValue(['Action','action',' Drama ']),'Action, Drama');
    assert.equal(f.modal.normalizeEntryListValue('A, a, B'),'A, B');
    assert.equal(f.modal.sharedDataReady, true);
});
test('Library author search matches names, aliases and artists without other filters',()=>{
    const f=fixture();
    f.entries[1].authorAltNames=['Pen Name'];
    f.fields.set('lib-Test-search-rating-scale',{value:'hybrid'});
    function find(value){
        f.fields.set('lib-Test-search-author',{value});
        return plain(f.L.SearchModules.pipeline.getFilteredEntries('Test').map(row=>row.id));
    }
    assert.deepEqual(find('WRIT'),['1']);
    assert.deepEqual(find('ink'),['1']);
    assert.deepEqual(find('pen name'),['2']);
    assert.deepEqual(find('missing'),[]);
});
test('real consumer outputs preserve form, rendering, stats, options, search and modal behavior',()=>{
    const f=fixture();
    for(const [key,value] of Object.entries({title:'One','title-alt-names':'One,Alias,alias',author:'Writer','author-alt-names':'writer,Other,other',artist:'Ink, ink, Paint',genre:'Action,action,Drama',tags:'Red,red,Blue'}))f.fields.set('lib-Test-'+key,{value});
    const row=plain(f.form.getFormData('Test'));
    assert.deepEqual(row.titleAltNames,['Alias']);assert.deepEqual(row.authorAltNames,['Other']);assert.equal(row.artist,'Ink, Paint');assert.equal(row.genre,'Action, Drama');assert.deepEqual(row.tags,['Red','Blue']);
    assert.equal(f.render.toDisplayCsv('A,a,B'),'A, B');assert.deepEqual(plain(f.stats.toList('A,a,B')),['A','B']);
    f.fields.set('lib-Test-search-genre',f.select);f.L.OptionsUpdaters.updateGenreOptions('Test');assert.deepEqual(f.select.children.map(x=>x.value),['Action','Drama','Mystery']);
    f.fields.set('lib-Test-search-genre',{value:'action'});f.fields.set('lib-Test-search-tags',{value:'blue'});f.fields.set('lib-Test-search-author',{value:'ink'});f.fields.set('lib-Test-search-rating-scale',{value:'hybrid'});
    assert.deepEqual(plain(f.L.SearchModules.pipeline.getFilteredEntries('Test').map(x=>x.id)),['1']);
    assert.deepEqual(plain(f.modal.normalizeSourceList('A,a,B')),['A','B']);
});
test('all six facades call the one owner; no silent fallback or array behavior drift',()=>{
    const f=fixture();let calls=0;const original=f.L.UIShared.parseUniqueCsvList;
    f.L.UIShared.parseUniqueCsvList=value=>{calls++;return original(value);};
    for(const fn of [f.form.parseUniqueCsvList,f.search.parseUniqueCsvList,f.stats.parseUniqueCsvList,f.modal.parseUniqueCsvList,f.render.toUniqueList])assert.deepEqual(plain(fn('A,a,B')),['A','B']);
    f.fields.set('lib-Test-search-genre',f.select);f.L.OptionsUpdaters.updateGenreOptions('Test');assert.equal(calls,7);
    assert.deepEqual(plain(f.render.toUniqueList(['A,B'])),['A,B']);assert.deepEqual(plain(f.stats.toList(['A,B'])),['A,B']);assert.deepEqual(plain(f.modal.normalizeSourceList(['A,B'])),['A,B']);assert.equal(calls,7);
    const missing=fixture(false);
    for(const fn of [missing.form.parseUniqueCsvList,missing.search.parseUniqueCsvList,missing.stats.parseUniqueCsvList,missing.modal.parseUniqueCsvList,missing.render.toUniqueList])assert.throws(()=>fn('A'),/UIShared|parseUniqueCsvList/);
    missing.fields.set('lib-Test-search-genre',missing.select);assert.throws(()=>missing.L.OptionsUpdaters.updateGenreOptions('Test'),/UIShared|parseUniqueCsvList/);
    assert.deepEqual(plain(missing.stats.toList(['A,B'])),['A,B']);assert.equal(missing.modal.normalizeStoredUrl('example.com'),'https://example.com');
    missing.run(owner);assert.deepEqual(plain(missing.stats.parseUniqueCsvList('A,a,B')),['A','B']);
});
test('authored manifest reducer and actual boot bucket functions put owner before every consumer',()=>{
    const ctx=vm.createContext({window:{},URL});
    const refs=[...read('EveOS.html').matchAll(/<script\s+src="(js\/config\/manifest(?:\/[^"?]+)?\.js)\?[^"\s]+"/g)].map(m=>m[1]);
    assert.ok(refs.includes('js/config/manifest.js'));for(const ref of refs)vm.runInContext(read(ref),ctx,{filename:ref});
    const loader=read('js/script-loader.js');const start=loader.indexOf('    function isExternalScript('),end=loader.indexOf('    function loadScript(',start);assert.ok(start>=0&&end>start);assert.match(loader,/s\.async = false;/);
    const bucket=vm.runInContext(`(function(scripts){${loader.slice(start,end)}\nreturn getBootBuckets;})`,ctx)(ctx.window.EveModuleManifest.scripts);
    for(const href of ['file:///C:/EveOS/EveOS.html','http://localhost:8765/EveOS.html','https://example.test/EveOS.html']){
        ctx.window.location=new URL(href);const critical=Array.from(bucket().criticalScripts,x=>x.split('?')[0]);
        assert.equal(critical.filter(x=>x===owner).length,1);const i=critical.indexOf(owner);for(const c of consumers)assert.ok(critical.indexOf(c)>i,`${href}: ${c} must follow ${owner}`);
    }
});
test('derived ratings render only real scores, trimmed, and nothing without one',()=>{
    const {render}=fixture();
    assert.equal(render.renderDerivedRatings({apiAverage10:7.5,apiWeighted10:8,hybrid10:'7.25',confidence:0.8}),'<p><strong>Derived:</strong> API Avg: 7.5 | API Weighted: 8 | Unified: 7.25 | Confidence: 0.8</p>');
    assert.equal(render.renderDerivedRatings({hybrid10:6.333}),'<p><strong>Derived:</strong> Unified: 6.33</p>');
    assert.equal(render.renderDerivedRatings({confidence:0.9}),'','confidence alone is not a rating');
    assert.equal(render.renderDerivedRatings({apiAverage10:'n/a'}),'');
    assert.equal(render.renderDerivedRatings(null),'');
});
