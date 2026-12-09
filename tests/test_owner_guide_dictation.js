'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const {test} = require('node:test');
const source = fs.readFileSync('static/workspace_tools.js','utf8');

function setup({native=false,android=false,browser=false,embedded=true,answer='started'}={}) {
  const handlers={}, micEvents={}, requests=[], recognitions=[], pending=new Map();
  let timer=0, focused=0;
  const node=(events={})=>({children:[],textContent:'',addEventListener:(type,fn)=>{events[type]=fn;},
    replaceChildren(){},setAttribute(){},append(...items){this.children.push(...items);if(!this.value)this.value=items[0]?.value;}});
  const mic=node(micEvents);mic.before=select=>{mic.language=select;};
  const input={value:'',maxLength:2000,focus:()=>{focused++;}};
  const composer={...node(),elements:{question:input}};
  const status=node(),selectors={'[data-chat-mic]':mic,'[data-chat-form]':composer,'[data-chat-status]':status};
  const assistant={...node(handlers),open:true,querySelector:s=>selectors[s]??node(),querySelectorAll:()=>[]};
  const notices={...node(),querySelector:()=>node()};
  const root={dataset:{notices:'/fixture/notifications',assistant:'/fixture/assistant'},hasAttribute:()=>embedded};
  const mockBrowser=function(){this.start=()=>recognitions.push(this);this.stop=()=>this.onend();this.abort=()=>this.onend();};
  const window={addEventListener:(type,fn)=>{handlers[type]=fn;},setInterval:()=>1};
  if(browser)window.SpeechRecognition=mockBrowser;
  window.parent=embedded?{document:{body:{hasAttribute:key=>native&&key==='data-native-guide-dictation'}},prompt:(method,lang)=>{
    requests.push([method,lang]);return answer;
  }}:window;
  const document={body:{dataset:{}},querySelector:s=>({'#workspace-tools':root,'#assistant-dialog':assistant,'#notices-dialog':notices}[s]??null),
    querySelectorAll:()=>[],createElement:()=>node(),addEventListener:(type,fn)=>{handlers[type]=fn;}};
  vm.runInNewContext(source,{window,document,location:{pathname:'/workspace/assistant'},navigator:{userAgent:android?'Mozilla/5.0 (Linux; Android 14; Device; wv) AppleWebKit/537.36':'Chrome'},
    sessionStorage:{getItem:()=>null},fetch:async path=>{requests.push(path);return {ok:true,json:async()=>({events:[]})};},
    setTimeout:fn=>{pending.set(++timer,fn);return timer;},clearTimeout:id=>pending.delete(id)});
  return {input,mic,assistant,status,handlers,requests,recognitions,pending,focused:()=>focused,click:()=>micEvents.click()};
}

test('Owner Guide uses the native Urdu recognizer by default and never sends the question automatically',()=>{
  const f=setup({native:true,android:true});f.input.value='دلائل';f.click();f.click();
  assert.deepEqual(f.requests,['/fixture/notifications',['schoolflow:guide-dictation','ur-PK']]);
  f.handlers['schoolflow:guide-dictation-result']({detail:'  آج کتنے بچے حاضر ہیں؟  '});
  assert.equal(f.input.value,'دلائل آج کتنے بچے حاضر ہیں؟');assert.equal(f.focused(),1);assert.equal(f.pending.size,0);
  assert.match(f.status.textContent,/متن چیک کریں/);
  f.handlers['schoolflow:guide-dictation-result']({detail:'duplicate notification'});
  assert.equal(f.input.value,'دلائل آج کتنے بچے حاضر ہیں؟');
});

test('English may be selected; cancelled native recognition leaves the draft and focuses keyboard mic',()=>{
  const f=setup({native:true});f.input.value='My draft';f.mic.language.value='en-PK';f.click();
  assert.deepEqual(f.requests.at(-1),['schoolflow:guide-dictation','en-PK']);
  f.handlers['schoolflow:guide-dictation-result']({detail:''});
  assert.equal(f.input.value,'My draft');assert.equal(f.focused(),1);assert.match(f.status.textContent,/keyboard/);
});

test('old Android APK offers keyboard dictation even if WebView advertises Web Speech',()=>{
  const f=setup({android:true,browser:true});f.click();
  assert.deepEqual(f.requests,['/fixture/notifications']);
  assert.equal(f.recognitions.length,0);assert.equal(f.focused(),1);assert.match(f.status.textContent,/کی بورڈ/);
});

test('desktop Workspace Assistant uses browser speech and writes its final transcript',()=>{
  const f=setup({embedded:false,browser:true});f.input.value='fee';f.click();
  const [r]=f.recognitions;assert.equal(r.lang,'en-PK');
  r.onresult({results:[[{transcript:' paid today'}]]});r.onend();
  assert.equal(f.input.value,'fee paid today');assert.equal(f.focused(),1);assert.equal(f.mic.textContent,'Microphone');
});

test('closing the Guide discards stale native results',()=>{
  const f=setup({native:true});f.click();f.assistant.open=false;f.handlers.close();
  f.handlers['schoolflow:guide-dictation-result']({detail:'stale'});
  assert.equal(f.input.value,'');assert.equal(f.pending.size,0);
});
