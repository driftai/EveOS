'use strict';
const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const os=require('node:os');
const path=require('node:path');
const {randomUUID}=require('node:crypto');
const {createQualificationWait}=require('../qualification-wait.cjs');
function fixture(t){
 let now=10000,alive=true;
 const root=fs.mkdtempSync(path.join(os.tmpdir(),'novawatch-owned-'));
 t.after(()=>fs.rmSync(root,{recursive:true,force:true}));
 const directory=path.join(root,'NovaWatch');
 const f='isolated/data/runtime/smoke-results/timed-qualification/affected-20261219T201022873498Z/report.json';
 const report=path.join(root,f);
 fs.mkdirSync(directory);fs.mkdirSync(path.dirname(report),{recursive:true});
 const r={id:randomUUID(),pid:12345,report:f,registeredAt:now,deadline:now+100000};
 const make=()=>createQualificationWait({directory,clock:()=>now,processAlive:()=>alive});
 const write=(o={})=>fs.writeFileSync(path.join(directory,'qualification-wait.json'),JSON.stringify({...r,...o}));
 write();return {read:make(),make,write,report,dead:()=>alive=false,advance:ms=>now+=ms};
}
test('only a complete terminal report resolves a held run and the acknowledged result survives restart',t=>{
 const f=fixture(t);
 assert.equal(f.read().state,'waiting');
 fs.writeFileSync(f.report,'{"schema":');
 assert.equal(f.read().state,'waiting');
 fs.writeFileSync(f.report,JSON.stringify({schema:'eveos.timed-qualification.v3',status:'PASS'}));
 assert.equal(f.read().reason,'qualification result ready: PASS');
 f.read().acknowledge();
 assert.equal(f.make()(),null);
});
test('process disappearance has a grace window; timeouts cannot make an unbounded wait',t=>{
 const f=fixture(t);f.dead();
 assert.equal(f.read().state,'waiting');
 f.advance(5000);
 assert.match(f.read().reason,/exited without/);
 f.write({deadline:10001});assert.match(f.read().reason,/timed out/);
 f.write({deadline:10**12});assert.equal(f.read(),null);
});
test('out-of-scope report paths and stale registrations do not hold the timer',t=>{
 const f=fixture(t);f.write({report:'../private/report.json'});
 assert.equal(f.read(),null);
 f.write();f.advance(3000000);assert.equal(f.read(),null);
});
