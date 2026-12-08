'use strict';
const {test} = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const crypto = require('node:crypto').webcrypto;
const script = fs.readFileSync(require('node:path').join(__dirname, '../static/owner-device-ai.js'), 'utf8');

function fixture(ready = true, starts = true) {
  const events = {}, sent = [], allocated = new Map();
  const options = ['Daily fees', 'Student attendance'].map(textContent => ({textContent, hidden: true}));
  const status = {textContent: ''};
  const panel = {isConnected:true, dataset:{question:'آج کا ریکارڈ؟', working:'working', unavailable:'regular reports', suggestion:'possible'},
    querySelector: () => status, querySelectorAll: () => options};
  const button = {disabled:false, closest: () => panel};
  const document = {body:{hasAttribute: () => ready},addEventListener: (type, fn) => {events[type] = fn;}};
  const window = {addEventListener: document.addEventListener,prompt: (name, body) => {
    assert.equal(name, 'schoolflow:owner-report-ai'); sent.push(JSON.parse(body)); return starts ? 'started' : 'unavailable';
  }};
  vm.runInNewContext(script,{window,document,crypto,setTimeout:f=>{allocated.set(1,f);return 1;},clearTimeout:id=>allocated.delete(id)});
  const click = () => events.click({target:{closest:()=>button}});
  const reply = (ticket, choice) => events['schoolflow:owner-report-ai-result']({detail:{ticket, choice}});
  return {click,reply,button,status,options,sent,panel,allocated};
}

test('without native model the report page never prompts or consumes the regular flow', () => {
  const p=fixture(false); p.click(); assert.equal(p.sent.length,0); assert.equal(p.button.disabled,false);
});
test('a matching ticket reveals only a report link and does not open it', () => {
  const p=fixture(); p.click(); p.click();
  assert.equal(p.sent.length,1);
  const request = p.sent[0];
  assert.deepEqual(Object.keys(request).sort(),['labels','question','ticket']);
  assert.deepEqual(request.labels,['Daily fees','Student attendance']);
  p.reply('other request', 1); assert.equal(p.options[0].hidden,true);
  p.reply(request.ticket, 2);
  assert.deepEqual(p.options.map(x=>x.hidden),[true,false]);
  assert.equal(p.status.textContent,'possible');
});
test('timeouts, invalid indexes and native refusal preserve ordinary reporting', () => {
  for(const outcome of ['timeout','bad-index','unavailable']){
    const p=fixture(true,outcome!=='unavailable'); p.click();
    if(outcome==='timeout')p.allocated.get(1)();
    if(outcome==='bad-index')p.reply(p.sent[0].ticket,123);
    assert.equal(p.button.disabled,false); assert.equal(p.status.textContent,'regular reports');
    assert.ok(p.options.every(a=>a.hidden));
  }
});
