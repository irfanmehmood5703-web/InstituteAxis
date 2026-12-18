/* Test the real dashboard script with a small DOM/form harness, no server or browser. */
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const source = fs.readFileSync(path.join(__dirname, '../static/dashboard.js'), 'utf8');
const tick = () => new Promise(resolve => setImmediate(resolve));

function fixture(personal = true) {
  const handlers = {};
  const calls = [];
  const panel = {open: true, addEventListener: (event, callback) => {handlers[event] = callback;},
    querySelector: () => retry};
  const retry = {hidden:true, addEventListener: (event, callback) => {handlers.retry = callback;}};
  const status = {textContent:''};
  const form = {action:'/workspace/dashboard/layout',elements:{version:{value:0}}};
  function picker(keys) {
    const list = {children:[],insertBefore(row,sibling) {
      this.children.splice(this.children.indexOf(row),1);
      this.children.splice(this.children.indexOf(sibling),0,row);
    }};
    for (const key of keys) {
      list.children.push({key,parentNode:list,
        get previousElementSibling() {return list.children[list.children.indexOf(this)-1] || null;},
        get nextElementSibling() {return list.children[list.children.indexOf(this)+1] || null;}
      });
    }
    return list;
  }
  const summary = picker(['students','active','total-dues']);
  const widgets = picker(['queries','active','due']);
  const keys = list => list.children.map(row => row.key);
  const document = {
    addEventListener: (event,callback) => {assert.equal(event,'DOMContentLoaded');callback();},
    querySelector: () => personal ? form : null,
    querySelectorAll: () => [],
    getElementById: id => id==='dashboard-customise' ? panel : status
  };
  class FormData {
    constructor() { this.data={summary_order:keys(summary),order:keys(widgets),version:form.elements.version.value}; }
    set(key,value) {this.data[key]=value;}
  }
  const fetch = (url,{body}) => new Promise(resolve => calls.push({data:body.data,resolve}));
  let reloads=0;
  vm.runInNewContext(source,{document,FormData,fetch,window:{location:{reload:()=>{reloads++;}}}});
  function move(list,key,direction) {
    const row=list.children.find(item=>item.key===key);
    const button={dataset:list===summary ? {moveSummary:direction} : {moveWidget:direction},
      closest:()=>row,focus(){}};
    handlers.click({target:{closest:()=>button}});
  }
  function resolve(index,version) {
    calls[index].resolve({ok:true,redirected:false,status:200,json:async()=>({version})});
  }
  return {summary,widgets,keys,move,calls,resolve,form,panel,status,retry,handlers,get reloads(){return reloads;}};
}

test('summary/widget moves stay in their own order lists and queued autosaves use the updated version',async()=>{
  const f=fixture();
  f.move(f.summary,'students','up');
  assert.equal(f.calls.length,0);
  f.move(f.summary,'total-dues','up');
  assert.deepEqual(f.calls[0].data.summary_order,['students','total-dues','active']);
  f.move(f.widgets,'due','up');
  f.move(f.summary,'total-dues','up');
  assert.equal(f.calls.length,1);
  f.resolve(0,1);
  await tick();
  assert.equal(f.calls.length,2);
  assert.deepEqual(f.calls[1].data.summary_order,['total-dues','students','active']);
  assert.deepEqual(f.calls[1].data.order,['queries','due','active']);
  assert.equal(f.calls[1].data.version,1);
  f.resolve(1,2);
  await tick();
  assert.equal(f.form.elements.version.value,2);
  assert.equal(f.status.textContent,'Dashboard settings saved.');
  f.panel.open=false;f.handlers.toggle();
  assert.equal(f.reloads,1);
});

test('failed autosave never silently reloads and reopens the controls',async()=>{
  const f=fixture();
  f.move(f.summary,'total-dues','up');
  f.panel.open=false;
  f.calls[0].resolve({status:422,json:async()=>({error:'Reload before editing again.'})});
  await tick();
  assert.equal(f.panel.open,true);
  assert.equal(f.reloads,0);
  assert.equal(f.status.textContent,'Reload before editing again.');
});

test('demo rows can be reordered without any persistent autosave request',()=>{
  const f=fixture(false);
  f.move(f.summary,'total-dues','up');
  assert.deepEqual(f.keys(f.summary),['students','total-dues','active']);
  assert.deepEqual(f.keys(f.widgets),['queries','active','due']);
  assert.equal(f.calls.length,0);
});
