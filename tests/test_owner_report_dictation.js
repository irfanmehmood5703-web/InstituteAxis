// Run with node --test tests/test_owner_report_dictation.js.
// Exercises the real browser script and simulated platform transcript, not
// speech recognition quality or an Android microphone permission prompt.
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const {test} = require('node:test');

test('owner native Urdu transcript submits once without an Ask tap', async () => {
  const events = {}, ui = {}, calls = [];
  const form = {
    action: 'https://example.invalid/owner-app/reports/ask?campus=North',
    querySelector: s => s === '[data-report-thread]' ? branch : ask,
  };
  const branch = {replaceChildren(...nodes) { ui.context = nodes; }};
  const ask = {}, speak = {addEventListener: (_, fn) => { events.click = fn; }};
  const status = {}, language = {value: 'ur-PK'}, input = {form, maxLength: 240, addEventListener: (_, fn) => {events.input = fn;}};
  const answer = {
    replaceChildren(html) { ui.answer = html; },
    focus() {}, scrollIntoView() {}, querySelectorAll: () => [],
  };
  const result = {localName: 'section'};
  const thread = {childNodes: [{localName: 'button'}]};
  const dictation = {
    hidden: true,
    querySelector: s => s === '[data-report-speak]' ? speak : status,
  };
  vm.runInNewContext(fs.readFileSync('static/owner-app.js','utf8'), {
    document: {
      body:{dataset:{view:'ask-reports'},hasAttribute: n => n === 'data-native-report-dictation'},
      querySelectorAll: () => [],
      getElementById: id => ({'report-question':input,'report-speech-language':language,'report-answer':answer}[id]),
      querySelector: s => s === '[data-report-dictation]' ? dictation : null,
    },
    window: {
      addEventListener: (e,h) => {events[e]=h;},
      prompt: (method,lang) => {
        assert.equal(method,'schoolflow:report-dictation');
        assert.equal(lang,'ur-PK');
        return 'started';
      }
    },
    FormData: function(f) {assert.equal(f,form);return [['question',input.value],['_csrf','fixture-csrf']];},
    URLSearchParams,
    fetch: async (path, options) => {
      calls.push({path,method:options.method,query:options.body.get('question'),csrf:options.body.get('_csrf')});
      return {ok:true,text:async()=>'<html></html>',url:form.action};
    },
    DOMParser: function() {this.parseFromString=()=>({querySelector:s=>s.includes('thread')?thread:result});},
    history: {replaceState(){}},
  });
  assert.equal(dictation.hidden,false);
  events.click();
  assert.equal(calls.length,0);
  events['schoolflow:report-dictation-result']({detail:' آج کتنی فیس وصول ہوئی؟ '});
  await new Promise(setImmediate);
  assert.deepEqual(calls,[{path:form.action,method:'POST',query:'آج کتنی فیس وصول ہوئی؟',csrf:'fixture-csrf'}]);
  assert.equal(ui.answer,result);
  assert.deepEqual(ui.context,thread.childNodes);
  assert.equal(ask.disabled,false);
  assert.equal(status.textContent,'');
  assert.equal(answer.hidden,false);
  events.input();
  assert.equal(answer.hidden,true);
});

test('a voice-driven campus change refreshes the form before the next typed question', async () => {
  const events = {}, campus = 'North', target = 'South';
  const field = value => ({namedItem:k=>({value:k==='campus'?value:'2026-12'})});
  const form = {action:'/owner-app/reports/ask?campus=North', elements:field(campus), querySelector:()=>ask};
  const ask = {}, language = {value:'ur-PK'}, input = {form,maxLength:240,addEventListener() {}}, speak = {
    addEventListener:(_,fn)=>{events.click=fn;},
  };
  const status = {}, dictation = {querySelector:s=>s==='[data-report-speak]'?speak:status};
  const post = [], loads = [];
  const resultUrl='https://example.invalid/owner-app/reports/ask?campus=South&report=fee-received';
  vm.runInNewContext(fs.readFileSync('static/owner-app.js','utf8'),{
    document:{
      body:{dataset:{view:'ask-reports'},hasAttribute:()=>true},
      querySelectorAll:()=>[],
      getElementById:id=>({'report-question':input,'report-speech-language':language,
                           'report-answer':{replaceChildren:()=>{throw Error('scope changed without navigation');}}}[id]),
      querySelector:s=>s==='[data-report-dictation]'?dictation:null,
    },
    window:{addEventListener:(t,f)=>{events[t]=f;},prompt:()=> 'started',
            location:{assign:url=>loads.push(url)}},
    FormData:function(){return [['question',input.value],['campus',form.elements.namedItem('campus').value]];},
    URLSearchParams,
    fetch:async(path,options)=>{
      post.push([path,options.body.get('campus'),options.body.get('question')]);
      return {ok:true,url:resultUrl,text:async()=> '<html></html>'};
    },
    DOMParser:function(){this.parseFromString=()=>({querySelector:s=> s==='#report-question'?
      {form:{elements:field(target)}} : {localName:'section'}});},
    history:{replaceState(){throw Error('scope change must use the new page');}},
  });
  events.click();
  events['schoolflow:report-dictation-result']({detail:'Fees received today at South campus'});
  await new Promise(setImmediate);
  assert.deepEqual(post,[['/owner-app/reports/ask?campus=North','North','Fees received today at South campus']]);
  assert.deepEqual(loads,[resultUrl]);
});
