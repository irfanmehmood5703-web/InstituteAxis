document.addEventListener('DOMContentLoaded',()=>{
 const panel=document.getElementById('dashboard-customise');
 const form=document.querySelector('#dashboard-layout[data-autosave]');
 const status=document.getElementById('dashboard-save-status');
 const retry=panel?.querySelector('[data-dashboard-retry]');
 const modeButtons=document.querySelectorAll('.dashboard-switch button');
 let saving=false;
 let queued=false;
 let saved=false;
 let failed=false;

 async function saveLayout() {
  if (!form) return;
  queued=true;
  if (saving) return;
  saving=true;
  failed=false;
  retry.hidden=true;
  modeButtons.forEach(button=>{button.disabled=true});
  status.textContent='Saving dashboard settings…';
  try {
   while (queued) {
    queued=false;
    const data=new FormData(form);
    data.set('action','autosave');
    const response=await fetch(form.action,{method:'POST',body:data});
    if (response.status===422) {
     const result=await response.json();
     throw new Error(result.error);
    }
    if (!response.ok || response.redirected) throw new Error('Could not save dashboard settings. Try again.');
    const result=await response.json();
    form.elements.version.value=result.version;
    saved=true;
   }
   status.textContent='Dashboard settings saved.';
  } catch (error) {
   failed=true;
   retry.hidden=false;
   status.textContent=error.message;
   panel.open=true;
  } finally {
   saving=false;
   modeButtons.forEach(button=>{button.disabled=false});
   refreshDashboard();
  }
 }

 function refreshDashboard() {
  if (saved && !saving && !failed && !panel.open) window.location.reload();
 }

 panel?.addEventListener('toggle',refreshDashboard);
 retry?.addEventListener('click',saveLayout);
 document.querySelectorAll('[data-open-dashboard]').forEach(link=>link.addEventListener('click',()=>{panel.open=true}));
 panel?.addEventListener('change',({target})=>{
  const row=target.closest('[data-dashboard-item]');
  if (row && target.name==='pinned' && target.checked) row.querySelector('[name="widgets"]').checked=true;
  if (row && target.name==='widgets' && !target.checked) row.querySelector('[name="pinned"]').checked=false;
  if (target.form===form) saveLayout();
 });
 panel?.addEventListener('click',event=>{
  const button=event.target.closest('[data-move-widget], [data-move-summary]');if(!button)return;
  const row=button.closest('[data-dashboard-item]');
  const direction=button.dataset.moveSummary || button.dataset.moveWidget;
  const sibling=direction==='up'?row.previousElementSibling:row.nextElementSibling;
  if(sibling){if(direction==='up')row.parentNode.insertBefore(row,sibling);else row.parentNode.insertBefore(sibling,row);button.focus();saveLayout()}
 });
 document.querySelectorAll('[data-dashboard-widget]').forEach(widget=>{
  const button=widget.querySelector('[data-expand-widget]');
  const scope=widget.closest('[data-dashboard-scope]').dataset.dashboardScope;
  const key='sf:dashboard:'+scope+':'+widget.dataset.dashboardWidget;
  const set=expanded=>{widget.classList.toggle('is-expanded',expanded);button.setAttribute('aria-pressed',String(expanded));button.textContent=expanded?'Collapse':'Expand'};
  try{set(localStorage.getItem(key)==='expanded')}catch{set(false)}
  button.addEventListener('click',()=>{const expanded=!widget.classList.contains('is-expanded');set(expanded);try{localStorage.setItem(key,expanded?'expanded':'closed')}catch{}});
 });

});
