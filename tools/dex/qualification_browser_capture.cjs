'use strict';

const assert=require('node:assert/strict');
const {createHash}=require('node:crypto');
const fs=require('node:fs');
const path=require('node:path');
const {pathToFileURL}=require('node:url');
const {attach}=require('../fixtures/storage/statement_coverage.cjs');
const {fixtures}=require('./qualification_observations.json');

const sha=bytes=>createHash('sha256').update(bytes).digest('hex');

function browserFixtureCapture(repo, fixture) {
    const configured=process.env.EVEOS_DEX_CAPTURE_DIR;
    if (!configured) return {attach:async()=>async()=>{},finish:()=>{}};
    const root=fs.realpathSync(configured);
    const relative=path.relative(fs.realpathSync(repo),root);
    assert(relative==='..'||relative.startsWith('..'+path.sep)||path.isAbsolute(relative),'External capture directory required');
    const policy=fixtures[fixture];
    assert.equal(policy?.collector,'browser');
    const cells=new Map(policy.sources.map(name=>[name,{path:name,sha256:sha(fs.readFileSync(path.join(repo,name))),
        events:new Map()}]));
    const phases=[];
    async function attachPage(page,address) {
        const origin=new URL(address);
        const file=origin.protocol==='file:';
        assert(file || (origin.protocol==='http:' && origin.hostname==='127.0.0.1'),'Owned fixture origin required');
        const context=page.context();
        const bindings=Object.fromEntries([...cells].map(([name,cell])=>[
            file ? pathToFileURL(path.join(repo,name)).href : new URL('/'+name,origin).href,
            {path:name,sha256:cell.sha256}
        ]));
        const collect=await attach(context,page,address,bindings,{
            versionedFile:file, statementPoints:policy.statementPoints===true
        });
        return async label=>{
            const actual=new URL(page.url());
            assert(actual.protocol===origin.protocol && (file || actual.origin===origin.origin),'Fixture origin changed');
            assert(!phases.some(phase=>phase.label===label),'Repeated browser observation phase');
            const observed=await collect(label);
            const seen=new Set();
            for (const row of observed.rows) {
                seen.add(row.path);
                const cell=cells.get(row.path);
                assert.equal(cell?.sha256,row.sha256,'Fixture source changed during capture');
                for (const range of row.ranges) cell.events.set(range.join(':'),range);
            }
            assert.deepEqual([...seen].sort(),policy.sources.slice().sort(),'Fixture did not execute all registered scripts');
            phases.push({label,origin:origin.protocol.slice(0,-1),chromium:context.browser()?.version()});
        };
    }
    function finish() {
        assert(phases.length>0,'Missing browser observation phases');
        const origins=[...new Set(phases.map(row=>row.origin))].sort();
        const bytes=JSON.stringify({schema:'eveos.dex.qualification-capture.v1',fixture,collector:'browser',
            environment:{chromium:phases[0].chromium,origins,statementPoints:policy.statementPoints===true,phases},
            cells:[...cells.values()].map(cell=>({...cell,events:[...cell.events.values()]}))});
        fs.writeFileSync(path.join(root,fixture+'.json'),bytes,{flag:'wx'});
        console.log('DEX_QUALIFICATION_CAPTURE',fixture,sha(bytes));
    }
    return {attach:attachPage,finish};
}

async function attachFileFixture(page, repo, fixture) {
    const capture=browserFixtureCapture(repo,fixture);
    const collect=await capture.attach(page,pathToFileURL(repo+path.sep).href);
    return async label=>{ await collect(label); capture.finish(); };
}

module.exports={attachFileFixture,browserFixtureCapture};
