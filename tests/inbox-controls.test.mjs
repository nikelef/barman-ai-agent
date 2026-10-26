import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';

test('inbox pause button uses the dashboard API method and payload', async () => {
  const nodes = new Map(), calls = [];
  const node = id => {
    if(!nodes.has(id)) nodes.set(id, {replaceChildren(){},append(){},textContent:''});
    return nodes.get(id);
  };
  const context = {window:{}, $:node, date:()=>'', document:{createElement:()=>node('element')},
    api:async(path,method='GET',payload)=>{
      calls.push({path,method,payload});
      if(method==='PATCH') {assert.equal(path,'/admin/settings');assert.equal(payload.inbox_auto_reply,false);return {};}
      return {running:true,inbox:'work@agentmail.to',poll_minutes:5,polls:1,replies_today:0,daily_limit:20,auto_reply:true,scope:'Work',attention:[]};
    }};
  vm.runInNewContext(readFileSync(new URL('../barman/static/inbox.js',import.meta.url),'utf8'),context);
  await context.window.refreshBarmanInbox();
  await node('inbox-toggle').onclick();
  assert.equal(calls.filter(x=>x.method==='PATCH').length,1);
});
