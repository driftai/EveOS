import test from 'node:test';
import assert from 'node:assert/strict';
import { createWorldPortal } from '../assets/js/world/world-portal.js';

function fixture(t, indexedDB) {
  const previous=Object.getOwnPropertyDescriptor(globalThis,'window');
  const notifications=[];
  Object.defineProperty(globalThis,'window',{configurable:true,writable:true,value:{indexedDB,
    localStorage:{setItem(){},getItem(){return null;}},dispatchEvent:event=>notifications.push(event.detail)}});
  t.after(()=>previous?Object.defineProperty(globalThis,'window',previous):delete globalThis.window);
  return { portal:createWorldPortal({}), notifications };
}
function world(id,name) { return {id,name,metadata:{},surface:{}}; }

test('adding an existing normalized world ID cannot replace its original record', async t=>{
  const {portal,notifications}=fixture(t);
  const first=await portal.addWorld(world('alpha','Original'));
  await assert.rejects(portal.addWorld(world(' ALPHA ','Overwritten')),/already exists/i);
  assert.equal(portal.getActiveWorld(),first);assert.equal(portal.getActiveWorld().name,'Original');
  assert.equal(notifications.filter(entry=>entry.action==='add').length,1);
});

test('failed persisted world addition never publishes a phantom library record', async t=>{
  const {portal,notifications}=fixture(t);
  await assert.rejects(portal.addWorld(world('failed','Failed'),{persist:true}),/IndexedDB is unavailable/);
  assert.equal(portal.getWorld('failed'),null);assert.equal(portal.activeWorldId,'earth');
  assert.equal(notifications.filter(entry=>entry.action==='add').length,0);
  await portal.addWorld(world('failed','Retry'));assert.equal(portal.getActiveWorld().name,'Retry');
});

test('world ID remains reserved while persistence is pending, and releases on failure', async t=>{
  let request;const {portal}=fixture(t,{open(){request={error:new Error('quota failure')};return request;}});
  const first=portal.addWorld(world('pending','First'),{persist:true});
  const result=first.then(value=>({value}),error=>({error}));
  const invisible=portal.getWorld('pending')===null;
  const duplicate=await portal.addWorld(world('pending','Duplicate')).then(value=>({value}),error=>({error}));
  request.onerror();const rejected=await result;
  assert.equal(invisible,true);assert.match(duplicate.error?.message||'',/already exists/i);
  assert.match(rejected.error?.message||'',/quota failure/);assert.equal(portal.getWorld('pending'),null);
  await portal.addWorld(world('pending','Retry'));assert.equal(portal.getActiveWorld().name,'Retry');
});

test('persisted world publishes and activates only after database commit', async t=>{
  const before=Object.getOwnPropertyDescriptor(globalThis,'IDBRequest');
  class FixtureRequest {};
  Object.defineProperty(globalThis,'IDBRequest',{configurable:true,writable:true,value:FixtureRequest});
  t.after(()=>before?Object.defineProperty(globalThis,'IDBRequest',before):delete globalThis.IDBRequest);
  let open, put, written, closed=0;
  const transaction={objectStore(){return {put(record){written=record;return put=new FixtureRequest();}};}};
  const database={transaction:()=>transaction,close(){closed++;}};
  const {portal,notifications}=fixture(t,{open(){return open={result:database};}});
  const pending=portal.addWorld(world('persisted','Saved'),{persist:true});
  assert.equal(portal.getWorld('persisted'),null);open.onsuccess();
  await Promise.resolve();assert.equal(written.id,'persisted');put.result='persisted';put.onsuccess();
  assert.equal(portal.getWorld('persisted'),null);assert.equal(portal.activeWorldId,'earth');
  transaction.oncomplete();const result=await pending;
  assert.equal(portal.getActiveWorld(),result);assert.equal(portal.getWorlds().find(item=>item.id==='persisted').saved,true);
  assert.equal(closed,1);assert.equal(notifications.filter(entry=>entry.action==='add').length,1);
});
