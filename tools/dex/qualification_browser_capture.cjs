'use strict';

const assert=require('node:assert/strict');
const {createHash}=require('node:crypto');
const fs=require('node:fs');
const path=require('node:path');
const {pathToFileURL}=require('node:url');
const {attach}=require('../fixtures/storage/statement_coverage.cjs');
const {fixtures}=require('./qualification_observations.json');

const sha=bytes=>createHash('sha256').update(bytes).digest('hex');

async function attachFileFixture(page, repo, fixture) {
    const configured=process.env.EVEOS_DEX_CAPTURE_DIR;
    if (!configured) return async()=>{};
    const root=fs.realpathSync(configured);
    const relative=path.relative(fs.realpathSync(repo),root);
    assert(relative==='..'||relative.startsWith('..'+path.sep)||path.isAbsolute(relative),'External capture directory required');
    const policy=fixtures[fixture];
    assert.equal(policy?.collector,'browser');
    const sourceFiles=new Map(policy.sources.map(name=>[name,path.join(repo,name)]));
    const bindings=Object.fromEntries([...sourceFiles].map(([name,file])=>[
        pathToFileURL(file).href,{path:name,sha256:sha(fs.readFileSync(file))}
    ]));
    const context=page.context();
    const collect=await attach(context,page,pathToFileURL(repo+path.sep).href,bindings,{versionedFile:true});
    return async label=>{
        assert.equal(new URL(page.url()).protocol,'file:');
        const observed=await collect(label);
        const cells=new Map([...sourceFiles].map(([name,file])=>[name,{path:name,sha256:sha(fs.readFileSync(file)),events:[]} ]));
        const seen=new Set();
        for (const row of observed.rows) {
            seen.add(row.path);
            assert.equal(cells.get(row.path)?.sha256,row.sha256,'File fixture source changed during capture');
            cells.get(row.path).events.push(...row.ranges);
        }
        assert.deepEqual([...seen].sort(),policy.sources.slice().sort(),'File fixture did not execute all registered scripts');
        const bytes=JSON.stringify({schema:'eveos.dex.qualification-capture.v1',fixture,collector:'browser',
            environment:{chromium:context.browser()?.version(),origins:['file'],instrumentedOrigin:'file',scenario:label},
            cells:[...cells.values()]});
        fs.writeFileSync(path.join(root,fixture+'.json'),bytes,{flag:'wx'});
        console.log('DEX_QUALIFICATION_CAPTURE',fixture,sha(bytes));
    };
}

module.exports={attachFileFixture};
