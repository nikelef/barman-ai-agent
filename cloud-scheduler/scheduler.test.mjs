import {test} from "node:test";
import assert from "node:assert/strict";
import {runScheduledDiscovery} from "./scheduler.mjs";

function database(overrides={}) {
  const state={state:"running",last_discovery:0,discovery_interval_minutes:360,...overrides};
  const writes={}; let release=false;
  return {writes,state,get released(){return release;}, async query(sql, args=[]) {
    if(sql.startsWith("SELECT key")) return {rows:Object.entries(state).map(([key,value])=>({key,value:JSON.stringify(value)}))};
    if(sql.startsWith("INSERT INTO settings")) {writes[args[0]]=JSON.parse(args[1]);return {rowCount:1};}
    if(sql.startsWith("INSERT INTO leases")) return {rowCount:state.claimed===false?0:1};
    if(sql.startsWith("DELETE FROM leases")) {release=true;return {rowCount:1};}
    throw new Error("Unexpected SQL");
  }};
}
const cfg={baseUrl:"https://fixture.example"};
test("due job starts online discovery and records heartbeat",async()=>{
  const db=database(); let calls=0;
  const result=await runScheduledDiscovery(db,cfg,async(url,options)=>{calls++;assert.equal(url.pathname,"/health/ready");assert.equal(options.method,"GET");assert.equal(options.headers,undefined);return Response.json({status:"ok"});},()=>100000);
  assert.equal(result.status,"worker_awake");assert.equal(result.pc_required,false);assert.equal(calls,1);
  assert.equal(db.writes.cloud_scheduler_last_run,100000);assert.equal(db.released,true);
});
test("not due means no web-service keep-alive request",async()=>{
  const db=database({last_discovery:99999});
  const result=await runScheduledDiscovery(db,cfg,()=>{throw new Error("Should not contact Render");},()=>100000);
  assert.equal(result.status,"not_due");assert.equal(db.writes.cloud_scheduler_last_check,100000);
});
test("the two-hour scheduler wakes enabled mail or job workers even when discovery isn't due",async()=>{
  for(const enabled of [{inbox_enabled:true},{jobs_enabled:true}]) {
    const db=database({last_discovery:99999,...enabled});let calls=0;
    const result=await runScheduledDiscovery(db,cfg,async()=>{calls++;return Response.json({status:'ok'});},()=>100000);
    assert.equal(result.status,'worker_awake');assert.equal(calls,1);
    assert.equal(db.writes.cloud_scheduler_interval_minutes,120);
    assert.equal(db.writes.cloud_scheduler_mode,'active_workers');
  }
});
test("pausing skips scheduled wakes even when mail is enabled",async()=>{
  const result=await runScheduledDiscovery(database({state:'paused',inbox_enabled:true}),cfg,()=>{throw new Error('No requests');},()=>100000);
  assert.equal(result.status,'paused');
});
test("paused state is respected without waking the web service",async()=>{
  const result=await runScheduledDiscovery(database({state:"paused"}),cfg,()=>{throw new Error("No requests");},()=>100000);
  assert.equal(result.status,"paused");
});
test("a second invocation cannot duplicate the scheduled job",async()=>{
  const result=await runScheduledDiscovery(database({claimed:false}),cfg,()=>{throw new Error("No requests");},()=>100000);
  assert.equal(result.status,"already_claimed");
});
test("a failed cloud call releases the lease and schedules a later retry",async()=>{
  const db=database();
  await assert.rejects(runScheduledDiscovery(db,cfg,async()=>new Response("private failure detail",{status:503}),()=>100000),/cloud_discovery_trigger_failed/);
  assert.equal(db.released,true);assert.equal(db.writes.cloud_scheduler_status,"retry_next_tick");
});
test("validation branch cannot launch production work",async()=>{
  const result=await runScheduledDiscovery(database(),{...cfg,dryRun:true},()=>{throw new Error("No requests");},()=>100000);
  assert.equal(result.status,"validation_only");
});
