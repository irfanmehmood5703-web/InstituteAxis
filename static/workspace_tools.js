'use strict';
(()=>{
const root=document.querySelector('#workspace-tools');if(!root)return;
const csrf=root.dataset.csrf,assistant=document.querySelector('#assistant-dialog'),notices=document.querySelector('#notices-dialog');
const el=(tag,text,cls)=>{const n=document.createElement(tag);if(text!==undefined)n.textContent=text;if(cls)n.className=cls;return n;};
const request=async(url,data)=>{const r=await fetch(url,{method:data?'POST':'GET',body:data,headers:{Accept:'application/json'}});if(r.redirected)throw Error('Your session changed. Sign in and reopen this page.');const json=await r.json().catch(()=>({}));if(!r.ok)throw Error(json.error||(r.status===403?'This action is not available to your account.':'Unable to complete this request. Reload and try again.'));return json;};
const form=data=>{const f=new FormData();f.set('_csrf',csrf);for(const [k,v]of Object.entries(data))f.set(k,v);return f;};
const open=dialog=>{if(dialog&&!dialog.open)dialog.showModal();};
for(const d of [assistant,notices].filter(Boolean)){d.querySelector('[data-close]').addEventListener('click',()=>d.close());d.addEventListener('click',e=>{if(e.target===d){const r=d.getBoundingClientRect();if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)d.close();}});}
if(assistant){
const stream=assistant.querySelector('[data-chat-stream]'),status=assistant.querySelector('[data-chat-status]'),composer=assistant.querySelector('[data-chat-form]'),input=composer.elements.question,history=assistant.querySelector('[data-chat-history-list]');let chat='',busy=false,pending=null;
const scope=document.body.dataset.advancedScope||'school';const hiddenKey='sf-assistant-hide:'+scope+':'+location.pathname;
try{if(sessionStorage.getItem(hiddenKey))document.querySelector('.assistant-launcher').hidden=true;}catch{}
const bubble=(role,body,mode,links=[])=>{if(stream.querySelector('.assistant-welcome'))stream.replaceChildren();const b=el('article',undefined,'assistant-bubble '+(role==='user'?'mine':''));b.append(el('strong',role==='user'?'You':'InstituteAxis · '+mode),el('p',body));for(const link of links){if(typeof link.url==='string'&&link.url.startsWith('/workspace/how-to/')&&!link.url.startsWith('//')){const a=el('a',link.title);a.href=link.url;b.append(a);}}
if(role!=='user'&&'speechSynthesis'in window){const read=el('button','Read aloud');read.type='button';read.addEventListener('click',()=>{if(speechSynthesis.speaking){speechSynthesis.cancel();return;}const s=new SpeechSynthesisUtterance(body);if(/[\u0600-\u06ff]/.test(body))s.lang='ur-PK';speechSynthesis.speak(s);});b.append(read);}stream.append(b);
if(ownerGuide&&role!=='user')stream.scrollTop+=b.getBoundingClientRect().top-stream.getBoundingClientRect().top-8;
else stream.scrollTop=stream.scrollHeight;};
const refreshHistory=async(show=false)=>{const d=await request(root.dataset.assistant+'/history');assistant.querySelector('[data-assistant-mode]').textContent=d.mode;assistant.querySelector('[data-ai-disclosure]').textContent='Built-in Guide mode uses saved InstituteAxis instructions. No AI credits are needed. No records are changed here.';if(show){history.replaceChildren(el('strong','Your recent chats'));if(!d.chats.length)history.append(el('p','No chats yet.'));for(const c of d.chats){const btn=el('button',c.title);btn.type='button';btn.addEventListener('click',async()=>{if(busy)return;try{const t=await request(root.dataset.assistant+'/chats/'+encodeURIComponent(c.id));chat=t.chat_id;pending=null;stream.replaceChildren();for(const turn of t.turns)bubble(turn.role,turn.body,turn.mode,turn.links);history.hidden=true;status.textContent='Showing up to 60 recent messages.';}catch(e){status.textContent=e.message;}});history.append(btn);}history.hidden=false;}};
document.querySelectorAll('[data-assistant-open]').forEach(b=>b.addEventListener('click',()=>{open(assistant);refreshHistory().catch(e=>status.textContent=e.message);input.focus();}));
assistant.querySelector('[data-chat-history]').addEventListener('click',()=>refreshHistory(true).catch(e=>status.textContent=e.message));
assistant.querySelector('[data-chat-new]').addEventListener('click',()=>{if(busy)return;chat='';pending=null;stream.replaceChildren(el('p','New chat. Ask about a InstituteAxis option.'));history.hidden=true;input.value='';status.textContent='';input.focus();});
assistant.querySelector('[data-chat-hide]').addEventListener('click',()=>{try{sessionStorage.setItem(hiddenKey,'1');}catch{}document.querySelector('.assistant-launcher').hidden=true;assistant.close();});
const send=async(action='guide',question=input.value.trim())=>{if(busy||!question)return;busy=true;status.textContent='Preparing reply…';for(const b of assistant.querySelectorAll('button'))if(!b.hasAttribute('data-close'))b.disabled=true;
try{if(!pending){const bytes=crypto.getRandomValues(new Uint8Array(32));const token=btoa(String.fromCharCode(...bytes)).replace(/\+/g,'-').replace(/\//g,'_').replace(/=+$/,'');pending={token,question,action,chat_id:chat};bubble('user',question,'');}
const d=await request(root.dataset.assistant+'/ask',form(pending));chat=d.chat_id;bubble('assistant',d.answer.body,d.answer.mode,d.answer.links);pending=null;input.value='';status.textContent='';}
catch(e){status.textContent=e.message+' Press Send to retry this same question, or New chat to start again.';}
finally{busy=false;for(const b of assistant.querySelectorAll('button'))b.disabled=false;}};
composer.addEventListener('submit',e=>{e.preventDefault();send();});
assistant.querySelectorAll('[data-chat-suggest]').forEach(b=>b.addEventListener('click',()=>{input.value=b.textContent;send();}));
assistant.querySelectorAll('[data-chat-action]').forEach(b=>b.addEventListener('click',()=>send(b.dataset.chatAction,b.textContent)));
const mic=assistant.querySelector('[data-chat-mic]'),Speech=window.SpeechRecognition||window.webkitSpeechRecognition;
const ownerGuide=root.hasAttribute('data-owner-assistant');let recognizer,nativeTimer,language;
if(ownerGuide){
 language=el('select');language.setAttribute('aria-label','Dictation language');
 for(const [value,label] of [['ur-PK','اردو'],['en-PK','English']]){const choice=el('option',label);choice.value=value;language.append(choice);}
 mic.before(language);
}
function ownerSpeechBridge(){
 if(!ownerGuide||window.parent===window)return false;
 try{return !!window.parent.document.body.hasAttribute('data-native-guide-dictation');}catch{return false;}
}
function keyboardMic(){
 status.textContent=language?.value==='ur-PK'?'سوال لکھیں یا فون کے کی بورڈ والا مائیک استعمال کریں۔':
     'Use the microphone on your keyboard or type your question.';
 input.focus();
}
function finishDictation(transcript){
 const text=typeof transcript==='string'?transcript.trim():'';
 if(!text){keyboardMic();return;}
 input.value=(input.value.trimEnd()+' '+text).trim().slice(0,input.maxLength>0?input.maxLength:2000);
 input.focus();
 status.textContent=language?.value==='ur-PK'?'متن چیک کریں، پھر بھیجیں۔':'Review the text, then send your question.';
}
function stopNativeDictation(){if(!nativeTimer)return;clearTimeout(nativeTimer);nativeTimer=null;mic.textContent='Microphone';}
window.addEventListener('schoolflow:guide-dictation-result',e=>{
 if(!nativeTimer||!assistant.open||!ownerSpeechBridge())return;
 stopNativeDictation();finishDictation(e.detail);
});
mic.addEventListener('click',()=>{
 if(nativeTimer)return;
 if(recognizer){recognizer.stop();return;}
 const lang=language?.value||(/[\u0600-\u06ff]/.test(input.value)?'ur-PK':'en-PK');
 if(ownerSpeechBridge()){
  nativeTimer=setTimeout(()=>{stopNativeDictation();keyboardMic();},60000);
  mic.textContent='Listening…';status.textContent=lang==='ur-PK'?'اپنا سوال بولیں۔':'Speak your question.';
  try{if(window.parent.prompt('schoolflow:guide-dictation',lang)==='started')return;}catch{}
  stopNativeDictation();keyboardMic();return;
 }
 // Older Android app builds have a native bridge only on the report page.
 // Their embedded browser has no dependable Web Speech service for this dialog.
 if(!Speech||(ownerGuide&&/Android.+; wv\)/i.test(navigator.userAgent))){keyboardMic();return;}
 try{
  const recent=new Speech();recognizer=recent;let spoken='';
  recent.lang=lang;recent.interimResults=false;
  recent.onresult=e=>{spoken=e.results[e.resultIndex||0]?.[0]?.transcript||'';};
  recent.onerror=()=>{if(recognizer===recent){recognizer=null;mic.textContent='Microphone';keyboardMic();}};
  recent.onend=()=>{if(recognizer!==recent)return;recognizer=null;mic.textContent='Microphone';if(assistant.open)finishDictation(spoken);};
  recent.start();mic.textContent='Stop dictation';status.textContent='Listening. Review the text before sending.';
 }catch{recognizer=null;mic.textContent='Microphone';keyboardMic();}
});
assistant.addEventListener('close',()=>{stopNativeDictation();if(recognizer){const recent=recognizer;recognizer=null;mic.textContent='Microphone';try{recent.abort();}catch{}}if('speechSynthesis'in window)speechSynthesis.cancel();});
if(document.querySelector('[data-auto-assistant]'))document.querySelector('[data-assistant-open]').click();
}
const list=notices.querySelector('[data-notice-list]'),noticeStatus=notices.querySelector('[data-notice-status]');
let visible=[],syncing=false,lastNoticeSnapshot='';
const refresh=async()=>{
 if(syncing)return;syncing=true;
 try{
  const d=await request(root.dataset.notices);
  document.querySelectorAll('[data-notice-count]').forEach(n=>{n.textContent=String(d.count);n.hidden=!d.count;});
  noticeStatus.textContent=d.events.length>=d.limit?'Showing the most recent events. Open the source reports for all records.':'';
  const snapshot=JSON.stringify(d.events);
  if(snapshot===lastNoticeSnapshot)return;
  lastNoticeSnapshot=snapshot;visible=d.events;
  list.replaceChildren();
  if(!visible.length)list.append(el('p','You’re up to date. No recent events available.'));
  for(const event of visible){
   const row=el('article',undefined,event.read?'notice-item read':'notice-item');
   row.append(el('strong',event.title),el('p',event.detail));
   const a=el('a','Open');a.href=event.url;
   a.addEventListener('click',async e=>{e.preventDefault();try{await request(root.dataset.notices+'/read',form({key:event.key,revision:event.revision}));location.assign(a.href);}catch(err){noticeStatus.textContent=err.message;}});
   row.append(a);list.append(row);
  }
 }catch(e){noticeStatus.textContent=e.message;}finally{syncing=false;}
};
document.querySelectorAll('[data-notices-open]').forEach(b=>b.addEventListener('click',()=>{open(notices);refresh();}));notices.querySelector('[data-notice-refresh]').addEventListener('click',refresh);
notices.querySelector('[data-notice-read-all]').addEventListener('click',async()=>{try{await request(root.dataset.notices+'/read',form({items:JSON.stringify(visible.map(e=>({key:e.key,revision:e.revision})))}));await refresh();}catch(e){noticeStatus.textContent=e.message;}});
if(document.querySelector('[data-auto-notices]'))document.querySelector('[data-notices-open]').click();else refresh();
// A logged-in school tab can receive new parent inquiries without a reload.
const refreshWhenVisible=()=>{if(!document.hidden)refresh();};
document.addEventListener('visibilitychange',refreshWhenVisible);
window.setInterval(refreshWhenVisible,60000);

})();
