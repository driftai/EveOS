'use strict';
const assert=require('node:assert/strict'),path=require('node:path');
const {chromium}=require('playwright');
const [root,url,profile]=process.argv.slice(2);
assert.match(url,/^http:\/\/127\.0\.0\.1:\d+\/$/);
const scripts=['data-state/data-state.detached-card-intent.js','data-transfer/data-transfer.shared.restore.js'];
(async()=>{
 let context;const errors=[],methods=[];
 const open=async()=>{
  context=await chromium.launchPersistentContext(profile,{headless:true,serviceWorkers:'block'});
  await context.route('**/*',r=>r.request().url().startsWith(url)?r.continue():r.abort());
  context.on('request',r=>{if(r.url().startsWith(url+'api/'))methods.push(r.method());});
  const page=await context.newPage();
  page.on('pageerror',e=>errors.push(String(e)));
  await page.goto(url);
  for (const file of scripts) await page.addScriptTag({path:path.join(root,'js/modules/features',file)});
  return page;
 };
 try{
  let page=await open();
  const warm=await page.evaluate(async()=>{
   const C=EveCoreStorage,L=EveLibrary,N=EveDataStore._modularSync,W=EveStorageRuntime.ownerWire,D=IDBStore;
   const T=EveDataTransfer,audio=EveAudioflixState,j='eve.modular.transaction.pending.v1';
   const rows=[],check=(name,pass)=>{rows.push({name,pass:!!pass});if(!pass)throw Error(name);};
   const scope={workspaceId:'main',categoryName:'Fixture'},owners=['eveLibraryConnections','eveLibraryData','eveV22Data'];
   await C.canUseIndexedDb();seedStoreFixture();
   // Two unrelated bookmarks make preservation of their relative order observable.
   const outside=window.links.find(row=>row.workspace==='other');
   window.links.push({...outside,id:'unrelated-order-witness',title:'Unrelated ordering witness'});
   const canonical=L.Storage.previewReviewedLibraryPersistence(L.State.getAllLibraries(),window.config);
   check('seed-library-shape',!!canonical);L.State.setAllLibraries(canonical.persistence);
   check('fresh-core-seed',(await C.flushOwnerPersistence(C.captureOwnerPersistence())).ok&&await loadData());
   check('seed-synced',(await N.contextSyncApi.syncNow()).ok&&await N.contextSyncApi.pullNow());
   const audioKey='eveAudioflixFallbackState';
   audio.ensure();audio.setItemHotkey('music','m1','ctrl+1');
   const flushed=await audio.flush('fixture-held-card-intent');
   check('durable-audio-seed',flushed.written&&flushed.mirrorWritten&&flushed.coreWritten===true&&
    (await EveAudioflixRecoveryMirror.write(audioKey,audio.durableSnapshot())).written);
   N.invalidateLocalStateHash();
   check('original-owners-synced',(await N.contextSyncApi.syncNow()).ok&&(await C.flushOwnerPersistence(C.captureOwnerPersistence())).ok);
   const original=(await N.requestJson('/api/eve-state/modular/load')).payload;
   const gen=N.state.transactionGeneration,target=structuredClone(original.state);
   check('original-generation-bound',gen&&gen===original.status.generation);
   const selected=target.bookmarks.links.find(row=>row.workspace==='main'&&row.category==='Fixture');
   selected.title='New selected bookmark title';
   const bucket=target.library.categories['main::Fixture'],entry='detached-card-fixture-extra-entry';
   bucket.entries.push({...bucket.entries[0],id:entry,title:'New selected library entry'});
   target.library.connections=target.library.connections.filter(row=>row.linkId!==selected.id);
   target.library.connections.push({id:'selected-replacement',workspace:'main',categoryName:'Fixture',linkId:selected.id,libraryEntryId:entry});
   const old=await T.inspectCanonicalPreparedRestore(target,gen);
   check('legacy-unscoped-shape',old.ok&&!Object.hasOwn(old,'scope'));
   const journal=JSON.stringify(await D.get(j));
   const bad=async(name,edit,reasons=['detached-card-scope-held'])=>{
    const candidate=structuredClone(target);edit(candidate);
    const seen=await T.inspectCanonicalPreparedRestore(candidate,gen,scope);
    check(name+': '+seen.reason,reasons.includes(seen.reason)&&JSON.stringify(await D.get(j))===journal);
   };
   await bad('foreign-card-change-in-allowed-links',candidate=>{
    candidate.bookmarks.links.find(r=>r.workspace==='other').title='Changed unrelated bookmark';
   });
   await bad('foreign-card-relative-order',candidate=>{
    const list=candidate.bookmarks.links,positions=list.map((r,i)=>r.workspace==='other'?i:-1).filter(i=>i>=0);
    assertFixtureOrder(positions);
    [list[positions[0]],list[positions[1]]]=[list[positions[1]],list[positions[0]]];
   });
   function assertFixtureOrder(positions) { if(positions.length!==2)throw Error('Need two exact unrelated links'); }
   await bad('cross-card-connection-refused',candidate=>{
    candidate.library.connections.at(-1).libraryEntryId=candidate.library.categories['other::Other'].entries[0].id;
   },['detached-card-scope-held','noncanonical-owner-projection','unsupported-owner-projection']);
   const review=await T.inspectCanonicalPreparedRestore(target,gen,scope);
   check('review-exact-scoped-three-owner',review.ok&&W(review.scope)===W(scope)&&W(review.changedKeys)===W(owners));
   const wrong=await T.reserveCanonicalPreparedRestore(target,gen,{...review,scope:{...scope,categoryName:'Other'}});
   check('changed-scope-after-review-refused',!wrong.ok&&JSON.stringify(await D.get(j))===journal);
   const result=await T.reserveCanonicalPreparedRestore(target,gen,review), saved=await D.get(j);
   check('exact-scoped-journal',result.ok&&saved.id===result.id&&W(saved.detached.scope)===W(scope)&&W(saved.detached.changedKeys)===W(owners));
   return {rows,id:result.id,scope,owners,gen,target,journalWire:W(saved)};
  });
  await context.close();page=await open();
  const stale=async route=>{
   const response=await route.fetch(),payload=await response.json();
   payload.state.metadata.date='different predecessor metadata witness';
   await route.fulfill({response,json:payload});
  };
  const loadURL=url+'api/eve-state/modular/load';
  await page.route(loadURL,stale);
  const staleResult=await page.evaluate(async id=>EveDataTransfer.inspectHeldCanonicalPreparedRestore(id),warm.id);
  assert.equal(staleResult.reason,'original-store-generation-or-source-changed');
  await page.unroute(loadURL,stale);
  const staged=await page.evaluate(async ({id,scope,owners,gen,target,journalWire})=>{
   const D=IDBStore,T=EveDataTransfer,N=EveDataStore._modularSync,W=EveStorageRuntime.ownerWire;
   const journal='eve.modular.transaction.pending.v1',slot='eve.modular.selection.core.v1';
   const rows=[],check=(name,pass)=>{rows.push({name,pass:!!pass});if(!pass)throw Error(name);};
   check('stale-predecessor-kept-original-journal-and-no-marker',W(await D.get(journal))===journalWire&&!(await D.hasKey(slot)));
   check('cold-reservation-still-holds-hydration',!(await loadData())&&window.__eveCoreStartupHold?.reason==='restore-prepared');
   const plan=await T.inspectHeldCanonicalPreparedRestore(id);
   check('cold-plan-exact-scope-and-owners',plan.ok&&W(plan.scope)===W(scope)&&W(plan.changedKeys)===W(owners)&&!plan.writeAuthorized&&!plan.settlementAuthorized);
   const s0=(await N.requestJson('/api/eve-state/modular/load')).payload,before=await D.readSelectionCoreSnapshot();
   const applied=await T.stageHeldCanonicalPreparedRestore({...plan,decision:'stage-detached-idb-owners',confirmed:true});
   check('private-stage-only',applied.ok&&applied.stageRetained&&!applied.writeAuthorized&&!applied.settlementAuthorized);
   const s1=(await N.requestJson('/api/eve-state/modular/load')).payload,after=await D.readSelectionCoreSnapshot();
   check('server-state-and-generation-unchanged',s0.status.generation===gen&&s1.status.generation===gen&&W(s0.state)===W(s1.state));
   for(const [key,value] of Object.entries({eveV22Data:target.bookmarks.links,eveLibraryData:target.library.categories,eveLibraryConnections:target.library.connections})){
    check('exact-physical-'+key,W(after['core_'+key].value)===W(value));
    delete before['core_'+key];delete after['core_'+key];
   }
   delete before[slot];delete after[slot];
   check('unchanged-companions-and-journal',W(before)===W(after)&&W(await D.get(journal))===journalWire);
   return rows;
  },warm);
  await context.close();page=await open();
  const reopened=await page.evaluate(async ({id,scope,journalWire})=>{
   const W=EveStorageRuntime.ownerWire,D=IDBStore;
   if(await loadData()||window.__eveCoreStartupHold?.reason!=='selection-preparation-retained')throw Error('cold held state lost');
   const saved=await D.get('eve.modular.transaction.pending.v1'),marker=await D.get('eve.modular.selection.core.v1');
   if(W(saved)!==journalWire||W(marker.detached.scope)!==W(scope))throw Error('cold scoped journal not retained exactly');
   return EveDataTransfer.inspectHeldDetachedCoreStage(id);
  },warm);
  assert.equal(reopened.ok,true);
  assert.deepEqual(reopened.changedKeys,warm.owners);
  for(const k of ['writeAuthorized','settlementAuthorized','rollbackAuthorized'])assert.equal(reopened[k],false);
  assert.deepEqual(errors,[]);
  assert.equal(methods.filter(method=>method!=='GET').join(','),'POST,POST');
  console.log(JSON.stringify({ok:true,warm:warm.rows,cold:staged,stalePredecessor:staleResult,coldReopened:reopened,
   generation:warm.gen,scope:warm.scope,requestMethods:methods,pageErrors:errors},null,2));
 }catch(e){console.error(e);process.exitCode=1;}
 finally{await context?.close();}
})();
