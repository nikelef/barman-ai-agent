// Exercise the real public-page script against a small DOM and HTTP boundary.
const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const html = fs.readFileSync(path.join(__dirname, '../barman/static/services.html'), 'utf8');
const script = fs.readFileSync(path.join(__dirname, '../barman/static/services.js'), 'utf8');
const orderId = 'buy_' + 'a'.repeat(32), token = 'b'.repeat(64);
const preview = {diagnostic_id:'diag_'+'c'.repeat(32), receipt_token:'d'.repeat(64), can_purchase:true, summary:'A public issue was observed.', findings:[{detail:'Tool listing failed.'}]};
const pendingOrder = {order_id:orderId, receipt_token:token, product_id:'integration-report', amount_cents:500, currency:'EUR', status:'pending', payment_status:'unpaid', livemode:false, qa:true, checkout_url:'https://checkout.stripe.com/c/pay/fixture', fulfillment:null};
const paidOrder = {...pendingOrder, status:'fulfilled', payment_status:'paid', checkout_url:null, fulfillment:{kind:'integration-diagnosis', findings:[]}};
const response = (body, status=200) => ({ok:status>=200&&status<300, status, json:async()=>body, text:async()=>String(body)});
const tick = () => new Promise(resolve => setImmediate(resolve));

async function harness(route, initial={}, hash='', pathname='/services') {
  const elements = {}, calls = [], memory = new Map([['barman-service-desk-v1', JSON.stringify(initial)]]);
  class Element {
    constructor(id, hidden=false) {this.id=id;this.hidden=hidden;this.disabled=false;this.checked=false;this.value='';this.textContent='';this.events={};this.children=[];}
    addEventListener(type, fn) {this.events[type]=fn;}
    async emit(type) {return this.events[type]?.({preventDefault(){}});}
    replaceChildren() {this.children=[];}
    append(child) {this.children.push(child);}
    removeAttribute(name) {delete this[name];}
    scrollIntoView() {}
    focus() {}
    click() {}
  }
  for (const match of html.matchAll(/<[^>]*\bid="([^"]+)"[^>]*>/g)) elements[match[1]] = new Element(match[1], /\shidden(?:\s|>)/.test(match[0]));
  const location = {pathname, origin:'https://fixture.example', hash, replace(value){this.replaced=value;}};
  const context = {
    document:{getElementById:id=>{assert.ok(elements[id], 'Known page element: '+id);return elements[id];},createElement:tag=>new Element(tag)},
    window:{addEventListener(){}}, location, sessionStorage:{getItem:key=>memory.get(key),setItem:(key,value)=>memory.set(key,value)},
    crypto:{randomUUID:(()=>{let n=0;return()=>`fixture-random-identifier-${++n}`;})()},
    URL, Blob, AbortController, setTimeout:()=>1, clearTimeout(){},
    fetch:async (url, options={})=>{
      calls.push({url,options});
      if (url==='/v1/catalog') return response({bar_state:'running',paid_products:[{id:'integration-report',available:true,amount_cents:500,currency:'EUR'}]});
      return route(url,options,calls);
    }
  };
  vm.runInNewContext(script, context); await tick();
  const start = async () => {
    elements['desk-url'].value='https://fixture.example/mcp'; elements['desk-protocol'].value='mcp';
    elements['desk-blocker'].value='The tool list never loads'; elements['desk-consent'].checked=true;
    await elements['desk-form'].emit('submit');
  };
  const choose = async () => {elements['desk-price-consent'].checked=true;await elements['desk-price-consent'].emit('change');await elements['desk-pay'].emit('click');};
  return {elements,calls,memory,start,choose,context};
}

test('a free preview does not create checkout and buying requires a separate exact-price choice', async () => {
  const h=await harness((url)=>response(url==='/v1/diagnostics'?preview:pendingOrder));
  await h.start();
  assert.equal(h.calls.filter(x=>x.url==='/v1/purchases').length,0);
  await h.elements['desk-pay'].emit('click');
  assert.equal(h.calls.filter(x=>x.url==='/v1/purchases').length,0);
  await h.choose();
  const call=h.calls.find(x=>x.url==='/v1/purchases'), body=JSON.parse(call.options.body);
  assert.equal(body.expected_total_cents,500);assert.equal(body.accept,true);assert.equal(body.source,'service-desk');
  assert.equal(h.elements['desk-checkout'].href,pendingOrder.checkout_url);
  assert.equal(h.elements['desk-download'].hidden,true);
});

test('an ambiguous checkout retries the same intent and blocks a new diagnostic', async () => {
  let attempts=0;
  const h=await harness((url)=>{
    if(url==='/v1/diagnostics') return response(preview);
    if(++attempts===1) throw new Error('Network lost after checkout creation');
    return response(pendingOrder);
  });
  await h.start();await h.choose();
  const original=h.calls.find(x=>x.url==='/v1/purchases').options.body;
  await h.elements['desk-new'].emit('click');
  h.elements['desk-url'].value='https://fixture.example/another';await h.elements['desk-form'].emit('submit');
  assert.equal(h.calls.filter(x=>x.url==='/v1/diagnostics').length,1);
  await h.elements['desk-pay'].emit('click');
  assert.equal(h.calls.filter(x=>x.url==='/v1/purchases')[1].options.body,original);
  assert.equal(JSON.parse(h.memory.get('barman-service-desk-v1')).requestPending,false);
});

test('Stripe return alone unlocks nothing; a verified paid receipt unlocks private downloads', async () => {
  let paid=false;
  const h=await harness((url)=>{
    if(url==='/v1/diagnostics') return response(preview);
    if(url==='/v1/purchases') return response(pendingOrder);
    if(url.endsWith('/report.md')) return response('# saved evidence');
    return response(paid?paidOrder:pendingOrder);
  });
  await h.start();await h.choose();await h.elements['desk-verify'].emit('click');
  assert.equal(h.elements['desk-download'].hidden,true);
  paid=true;await h.elements['desk-verify'].emit('click');
  assert.equal(h.elements['desk-download'].hidden,false);
  await h.elements['desk-download'].emit('click');
  const call=h.calls.find(x=>x.url.endsWith('/report.md'));
  assert.equal(call.options.headers.Authorization,'Bearer '+token);
  assert.ok(h.calls.every(x=>!x.url.includes(token)));
});

test('a cached paid status is reverified after reload before downloads are enabled', async () => {
  const h=await harness(()=>{throw new Error('Receipt temporarily unavailable');},{order:paidOrder},'#purchase');
  assert.equal(h.elements['desk-download'].hidden,true);
  assert.equal(h.elements['desk-json'].hidden,true);
  assert.ok(h.elements['purchase-error'].textContent.includes('unavailable'));
  assert.equal(h.calls.filter(x=>x.url==='/v1/purchases').length,0);
});

test('restoring a receipt verifies its token and cannot install an unverified purchase', async () => {
  let authorized=false;
  const h=await harness(()=>authorized?response(paidOrder):response({detail:'receipt_access_required'},401),{},'#purchase');
  const file={format:'barman-service-desk-recovery-v1',origin:'https://fixture.example',order_id:orderId,receipt_token:token};
  h.elements['desk-restore'].files=[{size:500,text:async()=>JSON.stringify(file)}];
  await h.elements['desk-restore'].emit('change');
  assert.equal(JSON.parse(h.memory.get('barman-service-desk-v1')).order,undefined);
  authorized=true;await h.elements['desk-restore'].emit('change');
  assert.equal(h.elements['desk-download'].hidden,false);
  assert.equal(JSON.parse(h.memory.get('barman-service-desk-v1')).order.order_id,orderId);
});

test('a non-Stripe checkout destination is never exposed as a payment link', async () => {
  const h=await harness(url=>response(url==='/v1/diagnostics'?preview:{...pendingOrder,checkout_url:'https://attacker.example/pay'}));
  await h.start();await h.choose();
  assert.equal(h.elements['desk-checkout'].hidden,true);assert.equal(h.elements['desk-checkout'].href,undefined);
  assert.ok(h.elements['desk-error'].textContent.includes('verified Stripe host'));
});

test('legacy home-page work links reach the existing dashboard without making requests', async () => {
  const h=await harness(()=>{throw new Error('No request expected');},{},'#work','/');
  assert.equal(h.context.location.replaced,'/dashboard#work');
  assert.equal(h.calls.length,0);
});

test('a lost second purchase keeps its intent locked even when an older paid receipt exists', async () => {
  const h=await harness(url=>{
    if(url==='/v1/purchases/'+orderId) return response(paidOrder);
    if(url==='/v1/diagnostics') return response(preview);
    throw new Error('Second checkout outcome unknown');
  },{order:paidOrder});
  await h.start();await h.choose();
  assert.equal(JSON.parse(h.memory.get('barman-service-desk-v1')).requestPending,true);
  h.elements['desk-url'].value='https://fixture.example/new';await h.elements['desk-form'].emit('submit');
  assert.equal(h.calls.filter(x=>x.url==='/v1/diagnostics').length,1);
});
