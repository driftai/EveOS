import test from "node:test";
import assert from "node:assert/strict";
import { createOuterToolSync } from "../assets/js/outer/outer-tool-sync.js";
const tool = {id:"orogen", commit:"a".repeat(40), syncSupported:true, syncEndpoint:"/sync", available:true};
const world = {id:"world-a", name:"A"};
const old = {worldKey:world.id, syncing:true, supported:true, revision:3, syncToken:"old", handoffId:"h", toolId:tool.id, sourceCommit:tool.commit, liveSourceCommit:tool.commit};
const response = payload => ({ok:true, json:async()=>payload});

test("a new registered owner cannot inherit the preceding handoff", async () => {
  const sync = createOuterToolSync({fetchImpl:async()=>response(old)});
  sync.adoptTool(tool);
  await sync.selectWorld(world);
  assert.equal(sync.getFrameContext().syncToken,"old");
  sync.adoptTool({...tool});
  assert.equal(sync.getFrameContext().syncToken,"old");
  sync.adoptTool({...tool,commit:"b".repeat(40)});
  assert.equal(sync.getFrameContext(),null);
  assert.equal(sync.getState().worldKey,world.id);
  assert.equal(sync.getState().revision,null);
  assert.equal(sync.getState().handoffId,null);
});

test("changing the endpoint invalidates an in-flight receipt and removal clears authority", async () => {
  let release;
  const pending = new Promise(resolve=>{release=resolve;});
  let delayed = true;
  const sync = createOuterToolSync({fetchImpl:async()=> delayed ? pending : response(old)});
  sync.adoptTool(tool);
  const selecting = sync.selectWorld(world);
  sync.adoptTool({...tool,syncEndpoint:"/replacement"});
  release(response(old));
  await selecting;
  assert.equal(sync.getFrameContext(),null);
  delayed = false;
  await sync.selectWorld(world);
  assert.equal(sync.getFrameContext().syncToken,"old");
  sync.adoptTool({...tool,syncEndpoint:"/replacement",available:false});
  assert.equal(sync.getFrameContext(),null);
  assert.equal(sync.isSupported(),false);
  sync.adoptTool(null);
  assert.equal(sync.getFrameContext(),null);
});

test("bridge rejects metrics while there is no exact frame context", async () => {
  const {createOuterToolBridge, OROGEN_BRIDGE_PROTOCOL, OROGEN_BRIDGE_VERSION} = await import("../assets/js/outer/outer-tool-bridge.js");
  const prior=globalThis.window; let receive; const received=[]; const sent=[];
  const origin="http://localhost:8770";
  globalThis.window={location:{href:origin+"/",origin},addEventListener:(_type,fn)=>{receive=fn;},removeEventListener(){},setTimeout:()=>1};
  try {
    const w={postMessage:message=>sent.push(message)};
    const bridge=createOuterToolBridge({onMetrics:detail=>received.push(detail)});
    const context={worldKey:world.id,worldName:world.name,revision:3,handoffId:"h",toolId:tool.id,sourceCommit:tool.commit};
    const session=bridge.attach({sourceWindow:w,sourceUrl:origin+"/outer/orogen/import.html",context}).bridgeSessionId;
    const deliver=(type,payload)=>receive({source:w,origin,data:{protocol:OROGEN_BRIDGE_PROTOCOL,version:OROGEN_BRIDGE_VERSION,type,bridgeSessionId:session,messageId:"m",sentAt:new Date().toISOString(),world:{key:world.id,name:world.name,revision:3,handoffId:"h",toolId:tool.id,sourceCommit:tool.commit},payload}});
    const metrics={landmassCount:0,landmasses:[],planetRadiusKm:1,units:{distance:"km",area:"km2"},source:{tool:"orogen",commit:tool.commit,method:"test"}};
    deliver("orogen.capabilities",{capabilities:["world-metrics@1","world-context@1"]});
    deliver("orogen.world-metrics",{metrics});
    assert.equal(received.length,1);
    bridge.updateWorld(null);
    deliver("orogen.world-metrics",{metrics});
    assert.equal(received.length,1);
    assert.equal(bridge.getState().worldKey,null);
    bridge.updateWorld(context);
    deliver("orogen.world-metrics",{metrics});
    assert.equal(received.length,2);
    bridge.destroy();
  } finally { globalThis.window=prior; }
});
