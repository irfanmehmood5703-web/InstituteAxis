document.addEventListener('DOMContentLoaded',()=>{
 document.querySelectorAll('.nav-menu').forEach(d=>d.addEventListener('toggle',()=>{if(d.open)document.querySelectorAll('.nav-menu').forEach(o=>{if(o!==d)o.open=false})}));
 document.addEventListener('click',e=>{if(!e.target.closest('.nav-menu'))document.querySelectorAll('.nav-menu').forEach(d=>d.open=false)});
 document.querySelectorAll('form').forEach(f=>{const update=()=>{const n=f.querySelectorAll('input[type=checkbox][name]:checked:not([name=_csrf])').length;f.querySelectorAll('[data-needs-selection]').forEach(b=>{b.disabled=!f.querySelector('input[name=ids]:checked,input[name=student_ids]:checked,input[name=employee_ids]:checked')||(b.hasAttribute('data-needs-template')&&!f.querySelector('input[name=template_id]:checked'))})};f.querySelectorAll('[data-select-all]').forEach(a=>a.addEventListener('change',()=>{f.querySelectorAll('tbody input[type=checkbox]:not(:disabled)').forEach(c=>c.checked=a.checked);update()}));f.addEventListener('change',update);update();});
 document.querySelectorAll('.table-search').forEach(input=>input.addEventListener('input',()=>{input.closest('.form-card').querySelectorAll('tbody tr').forEach(r=>r.hidden=!r.textContent.toLowerCase().includes(input.value.toLowerCase()))}));
 document.querySelectorAll('[data-add-row]').forEach(b=>b.addEventListener('click',()=>{const body=b.closest('form').querySelector('.repeat-table tbody');const row=body.firstElementChild.cloneNode(true);row.querySelectorAll('input,textarea').forEach(i=>{if(i.type==='checkbox')i.checked=false;if(['total','minimum','maximum'].includes(i.name)||!['date','number'].includes(i.type))i.value=''});body.append(row)}));
 document.addEventListener('click',e=>{const b=e.target.closest('[data-remove-row]');if(b&&b.closest('tbody').children.length>1)b.closest('tr').remove()});
 document.querySelectorAll('[data-expand]').forEach(b=>b.addEventListener('click',()=>document.querySelectorAll('.family-row').forEach(d=>d.open=b.dataset.expand==='true')));
 const totals=()=>document.querySelectorAll('[data-marks-row]').forEach(r=>{let sum=0;r.querySelectorAll('.mark-input').forEach(i=>{const s=i.closest('td').querySelector('.paper-state');i.disabled=!!s.value;if(!s.value)sum+=Number(i.value)||0});r.querySelectorAll('[data-retained-mark]').forEach(i=>sum+=Number(i.dataset.retainedMark)||0);r.querySelector('.marks-total').textContent=sum.toFixed(2)});document.addEventListener('input',totals);document.addEventListener('change',totals);totals();
 document.querySelectorAll('[data-widget-key]').forEach(c=>{const k='sf:widget:'+c.dataset.widgetKey;c.open=localStorage.getItem(k)==='open';c.addEventListener('toggle',()=>localStorage.setItem(k,c.open?'open':'closed'))});
});
document.addEventListener('DOMContentLoaded',()=>{
 document.querySelectorAll('[data-fee-plan]').forEach(form=>{
  const fmt=value=>(value/100).toLocaleString('en',{minimumFractionDigits:2,maximumFractionDigits:2});
  const update=()=>{let arrears=0,discount=0,net=0,actualTotal=0;
   const samePeriod=form.dataset.effective===form.querySelector('[name=effective]').value,pct=Number(form.querySelector('[name=percentage]').value)||0;
   form.querySelectorAll('[data-fee-line]').forEach(row=>{
    const base=Number(samePeriod?row.dataset.baseActual:row.dataset.actual),input=row.querySelector('[data-discount]'),d=Math.round((Number(input.value)||0)*100),a=Math.round((Number(row.querySelector('[data-arrears]').value)||0)*100);
    const excluded=Boolean(row.querySelector('[data-exclude-fee]')?.checked);
    const baseNet=base-d,increment=Math.round(baseNet*pct/100),actual=base+increment;
    input.max=String(base/100);if(!excluded){arrears+=a;discount+=d;net+=baseNet+increment;actualTotal+=actual;}
    row.querySelector('[data-net]').textContent=fmt(baseNet+increment);row.querySelector('[data-adjusted-actual]').textContent=fmt(actual);
    row.querySelector('[data-increment-note]').textContent=increment?' Includes increment '+fmt(increment)+' on net '+fmt(baseNet):'';
   });
   form.querySelectorAll('#student-custom-rows > div').forEach(row=>{
    const name=row.querySelector('[name^=custom_name_]');if(!name||!name.value.trim())return;
    const amount=row.querySelector('[name^=custom_amount_]'),rebate=row.querySelector('[name^=custom_discount_]'),owed=row.querySelector('[name^=custom_arrears_]');
    const base=Math.round((Number(amount?.value)||0)*100),d=Math.round((Number(rebate?.value)||0)*100),a=Math.round((Number(owed?.value)||0)*100);
    const inc=Math.round((base-d)*pct/100);actualTotal+=base+inc;discount+=d;net+=base-d+inc;arrears+=a;
    const preview=row.querySelector('[data-custom-net]');if(preview)preview.textContent=fmt(base-d+inc);
   });
   for(const [key,value] of Object.entries({arrears,discount,net,actual:actualTotal}))form.querySelector('[data-total-'+key+']').textContent=fmt(value);
  };
  form.addEventListener('input',update);form.addEventListener('change',update);update();
 });
});

document.addEventListener('DOMContentLoaded',()=>{
 const panels=[...document.querySelectorAll('details[data-advanced]')],button=document.querySelector('[data-advanced-toggle]');
 if(!panels.length||!button)return;
 const key='sf:advanced:'+document.body.dataset.advancedScope+':'+location.pathname;
 let preference=null;try{preference=localStorage.getItem(key)}catch(e){}
 let full=preference===null?document.body.dataset.advancedDefault==='full':preference==='full';
 panels.forEach(p=>p.open=full);button.hidden=false;
 const update=()=>{button.textContent=panels.some(p=>p.open)?'Hide advanced settings':'Show advanced settings';button.setAttribute('aria-expanded',String(panels.some(p=>p.open)))};
 panels.forEach(p=>p.addEventListener('toggle',update));update();
 button.addEventListener('click',()=>{full=!panels.some(p=>p.open);panels.forEach(p=>p.open=full);try{localStorage.setItem(key,full?'full':'light')}catch(e){}update()});
});

// Keep the signature with the last visible report row even after local search.
document.addEventListener('DOMContentLoaded',()=>{
 document.querySelectorAll('.report-table-output table:has([data-report-rows])').forEach(table=>{
  const body=table.querySelector('[data-report-rows]'),tail=table.querySelector('.report-print-tail'),signature=tail?.querySelector('.report-print-signature');
  if(!body||!signature)return;
  const rows=[...body.rows,...tail.rows].filter(row=>row!==signature);
  const place=()=>{rows.forEach(row=>body.append(row));const last=rows.filter(row=>!row.hidden).pop();if(last)tail.insertBefore(last,signature);signature.hidden=false;};
  table.closest('.report-table-output').querySelector('.table-search')?.addEventListener('input',place);
  window.addEventListener('beforeprint',place);
 });
});

document.addEventListener('DOMContentLoaded', () => {
  const sidebar = document.querySelector('[data-workspace-sidebar]');
  if (!sidebar) return;
  const toggle = sidebar.querySelector('.workspace-nav-toggle');
  const currentReport = sidebar.querySelector('.workspace-quick-reports a[aria-current="page"]');
  const currentLink = currentReport || sidebar.querySelector('.workspace-module a[aria-current="page"]');
  currentLink?.closest('details').setAttribute('open', '');
  toggle.setAttribute('aria-expanded', 'false');
  sidebar.setAttribute('data-nav-ready', '');
  toggle.addEventListener('click', () => {
    toggle.setAttribute('aria-expanded', String(toggle.getAttribute('aria-expanded') === 'false'));
  });
});

// A form save can reload the workspace document. Restore position only when
// the server returns to the same page and filters.
document.addEventListener('DOMContentLoaded', () => {
  const workspace = document.querySelector('.workspace-shell > main > .page-content');
  if (!workspace) return;

  const storageKey = 'ia:workspace-action-position';
  const pageKey = () => {
    const query = new URLSearchParams(location.search);
    query.sort();
    return location.pathname + '?' + query.toString() + location.hash;
  };
  const forms = () => [...workspace.querySelectorAll('form')];
  const formKey = form => form.id || (form.getAttribute('action') || '') + ':' + forms().indexOf(form);
  const identifyControl = control => {
    if (!control || !workspace.contains(control)) return null;
    if (control.id) return {id: control.id};
    if (!control.form || !control.name) return null;
    const matches = [...control.form.elements].filter(item => item.name === control.name);
    return {form: formKey(control.form), name: control.name, index: matches.indexOf(control)};
  };

  function remember(control) {
    const disclosures = [...workspace.querySelectorAll('details')];
    const position = {
      page: pageKey(),
      time: Date.now(),
      x: window.scrollX,
      y: window.scrollY,
      control: identifyControl(control),
      controlTop: control?.getBoundingClientRect().top,
      disclosures: disclosures.map((detail, index) => [detail.id || index, detail.open])
    };
    try { sessionStorage.setItem(storageKey, JSON.stringify(position)); } catch {}
  }

  let position;
  try {
    position = JSON.parse(sessionStorage.getItem(storageKey));
    sessionStorage.removeItem(storageKey);
  } catch {}
  if (position?.page === pageKey() && Date.now() - position.time < 120000) {
    const disclosures = [...workspace.querySelectorAll('details')];
    for (const [key, open] of position.disclosures || []) {
      const disclosure = typeof key === 'number' ? disclosures[key] : document.getElementById(key);
      if (disclosure?.matches('details') && workspace.contains(disclosure)) disclosure.open = open;
    }
    const restore = () => {
      const target = position.control;
      const control = target?.id ? document.getElementById(target.id)
        : target && [...(forms().find(form => formKey(form) === target.form)?.elements || [])]
            .filter(item => item.name === target.name)[target.index];
      const visible = control && workspace.contains(control) && control.getClientRects().length;
      const top = visible && position.y > 0 && Number.isFinite(position.controlTop)
        ? window.scrollY + control.getBoundingClientRect().top - position.controlTop : position.y;
      window.scrollTo({left: position.x, top, behavior: 'instant'});
      if (visible) control.focus({preventScroll: true});
    };
    if (document.readyState === 'complete') requestAnimationFrame(restore);
    else window.addEventListener('load', () => requestAnimationFrame(restore), {once: true});
  }

  workspace.addEventListener('submit', event => {
    const form = event.target;
    const submitter = event.submitter;
    const method = submitter?.getAttribute('formmethod') || form.method;
    const destination = submitter?.getAttribute('formtarget') || form.target;
    const action = new URL(submitter?.getAttribute('formaction') || form.action, location.href);
    if (method.toLowerCase() !== 'post' || action.origin !== location.origin
        || (destination && destination !== '_self')) return;
    queueMicrotask(() => {
      if (!event.defaultPrevented) remember(submitter || document.activeElement);
    });
  });

  workspace.addEventListener('workspace:before-reload', event => remember(event.detail?.control));
});

// Keep common criteria visible. Move optional controls within their existing
// form so their names, server query parameters, and handlers stay attached.
document.addEventListener('DOMContentLoaded', () => {
  const primaryGroups = [
    ['q', 'search', 'student_name', 'name', 'term', 'keyword'],
    ['day', 'date', 'month', 'bill_month', 'from', 'to', 'start', 'end', 'date_from', 'date_to'],
    ['campus', 'class_name', 'status', 'bill_status', 'state']
  ];
  const filterButtons = /^(apply|filter|search|load|fetch|show|run report|view report|refresh|find)/i;
  const applied = new URL(location.href);
  const fieldWrapper = '.field, .admission-filter-field, label';
  const fieldsIn = (container, form) => [...container.children].flatMap(wrapper => {
    if (!wrapper.matches(fieldWrapper)) return [];
    const controls = [...wrapper.querySelectorAll('select[name], input[name]:not([type=hidden])')];
    const control = controls[0];
    const name = wrapper.dataset.filterKey || control?.name;
    if (!name || controls.some(item => item.name !== name || item.form !== form)) return [];
    return controls.some(item => !item.disabled) || wrapper.dataset.filterKey
      ? [{wrapper, name, required: controls.some(item => item.required)}] : [];
  });

  for (const form of document.querySelectorAll('.workspace-shell .page-content form')) {
    if (form.method !== 'get') continue;
    const submit = [...form.elements].find(button =>
      button.type === 'submit' && filterButtons.test((button.textContent || button.value).trim()));
    if (!submit && !form.matches('.admission-filter-bar, .filter-grid, .report-controls, [role=search]')) continue;

    const action = new URL(form.action, applied);
    if (action.origin === applied.origin && action.pathname === applied.pathname && (!form.target || form.target === '_self')) {
      for (const control of form.elements) {
        if (!control.matches('select:not([multiple]), input:is([type=text], [type=search], [type=date], [type=month], [type=number], [type=tel], [type=email], :not([type]))')) continue;
        if (control.required || control.disabled || !control.name || !control.value ||
            !applied.searchParams.getAll(control.name).includes(control.value)) continue;
        control.addEventListener('blur', () => {
          if (!control.value.trim() && !control.disabled && !control.required) {
            control.value = '';
            form.requestSubmit();
          }
        });
      }
    }

    if (!form.hasAttribute('method') || form.closest('details') || form.querySelector('.workspace-more-filters') ||
        form.hasAttribute('data-plain-filters')) continue;

    const layouts = [form, ...form.querySelectorAll(':scope > :is(.fields-grid, .filter-grid)')];
    const fields = layouts.flatMap(container => fieldsIn(container, form));
    if (fields.length < 4) continue;

    const visible = new Set(fields.filter(({required}) => required));
    for (const [index, names] of primaryGroups.entries()) {
      const matching = fields.filter(({name}) => names.includes(name));
      // Keep a date range together and avoid repeating two name searches.
      const selected = index === 1 ? matching : matching.slice(0, 1);
      for (const field of selected) {
        if (visible.size < 3 || index === 1) visible.add(field);
      }
    }
    for (const field of fields) {
      if (visible.size >= 2) break;
      visible.add(field);
    }

    for (const field of fields) {
      if (field.wrapper.hasAttribute('data-filter-primary')) visible.add(field);
    }

    const optional = fields.filter(field => !visible.has(field));
    if (!optional.length) continue;
    form.classList.add('workspace-filter-compact');
    for (const layout of layouts.slice(1)) {
      if (fieldsIn(layout, form).length) layout.classList.add('workspace-filter-row');
    }
    const details = document.createElement('details');
    details.className = 'workspace-more-filters';
    const summary = document.createElement('summary');
    const params = new URLSearchParams(location.search);
    const active = optional.filter(({name}) => params.getAll(name).some(Boolean)).length;
    summary.textContent = active ? `More filters (${active} active)` : 'More filters';
    const grid = document.createElement('div');
    grid.className = 'workspace-more-filter-grid';
    fields.findLast(field => visible.has(field)).wrapper.after(details);
    grid.append(...optional.map(({wrapper}) => wrapper));
    details.append(summary, grid);
    details.addEventListener('invalid', () => { details.open = true; }, true);
  }
});
