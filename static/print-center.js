/* Unified, explicit printing for workspace pages, reports and standalone documents.
   The screen preview is a fallback; actual paper sizing still uses native print CSS. */
(() => {
  'use strict';
  if (window.InstituteAxisPrint) return;
  let toolbar, screenStyle, previousFocus, oldScroll;
  const printMedia = query => /(^|[\s,(])print(?=$|[\s,)])/i.test(query || '');
  const readRules = (sheet, inPrint = false, visited = new Set()) => {
    if (!sheet || visited.has(sheet)) return '';
    visited.add(sheet);
    let rules;
    try { rules = Array.from(sheet.cssRules || []); } catch (_) { return ''; }
    const convert = (items, active) => items.map(rule => {
      if (rule.type === 3) {
        const media = rule.media?.mediaText || '';
        return readRules(rule.styleSheet, active || printMedia(media), visited);
      }
      if (rule.type === 4) {
        const media = rule.media.mediaText;
        if (printMedia(media)) return convert(Array.from(rule.cssRules), true);
        if (active && !/\bscreen\b/i.test(media)) return rule.cssText;
        return '';
      }
      // Page rules belong to the native printer, not the unpaginated screen view.
      if (!active || rule.type === 6) return '';
      return rule.cssText;
    }).join('\n');
    return convert(rules, inPrint || printMedia(sheet.media?.mediaText));
  };
  function preview() {
    if (toolbar) return;
    previousFocus = document.activeElement;
    oldScroll = {x: window.scrollX, y: window.scrollY};
    screenStyle = document.createElement('style');
    screenStyle.media = 'screen';
    screenStyle.setAttribute('data-ia-print-preview','');
    const rules = Array.from(document.styleSheets).filter(s => !s.disabled)
      .map(sheet => readRules(sheet)).join('\n');
    screenStyle.textContent = rules + `
      html body #ia-print-assistant {
        display:flex!important;visibility:visible!important;position:fixed!important;
        inset:12px auto auto 12px!important;z-index:2147483647!important;
        max-width:calc(100vw - 24px)!important;width:820px!important;margin:0!important;padding:12px!important;box-sizing:border-box!important;
        gap:8px!important;align-items:center!important;flex-wrap:wrap!important;
        background:#fff!important;color:#173b2c!important;border:1px solid #80a996!important;
        border-radius:12px!important;box-shadow:0 4px 24px #123b3855!important;
        font:14px/1.35 system-ui,sans-serif!important;
      }
      html body #ia-print-assistant *{visibility:visible!important}
      html body #ia-print-assistant button{display:inline-block!important;min-height:36px!important;
        border:1px solid #176b4a!important;background:#176b4a!important;color:white!important;
        padding:8px 12px!important;border-radius:6px!important;cursor:pointer!important}
      html body #ia-print-assistant button[data-print-close]{background:white!important;color:#176b4a!important}
      html body #ia-print-assistant p{margin:0!important;flex-basis:100%!important;font-size:12px!important}
      html body.ia-print-preview-active{padding-top:var(--ia-preview-top, 180px)!important}
      html body.ia-print-preview-active .report-table-output .table{
        max-width:100%!important;overflow-x:auto!important
      }
      html body.ia-print-preview-active .report-table-output thead th{color:#173b2c!important}
    `;
    document.head.append(screenStyle);
    toolbar = document.createElement('aside');
    toolbar.id = 'ia-print-assistant';
    toolbar.className = 'no-print';
    toolbar.setAttribute('aria-label','Print preview controls');
    toolbar.innerHTML = '<strong>Print-ready preview</strong><button type="button" data-print-retry>Print / Save PDF</button><button type="button" data-print-close>Back to page</button><p role="status">If the system print window does not appear, retry or use your browser menu → Print. Check the phone’s print service if it still does not open.</p>';
    document.body.append(toolbar);
    document.body.classList.add('ia-print-preview-active');
    positionToolbar();
    window.visualViewport?.addEventListener('resize', positionToolbar);
    window.visualViewport?.addEventListener('scroll', positionToolbar);
    toolbar.querySelector('[data-print-retry]').addEventListener('click', nativePrint);
    toolbar.querySelector('[data-print-close]').addEventListener('click', close);
    // Keep the toolbar excluded even on standalone documents with no .no-print rule.
    const hide = document.createElement('style');
    hide.media='print'; hide.id='ia-print-assistant-hide';
    hide.textContent='#ia-print-assistant{display:none!important;visibility:hidden!important}';
    document.head.append(hide);
  }
  function positionToolbar() {
    if (!toolbar) return;
    document.body.style.setProperty('--ia-preview-top', (toolbar.offsetHeight + 24) + 'px');
    if (!window.visualViewport) return;
    const v = window.visualViewport;
    toolbar.style.setProperty('left', (v.offsetLeft + 12) + 'px', 'important');
    toolbar.style.setProperty('top', (v.offsetTop + 12) + 'px', 'important');
    toolbar.style.setProperty('width', Math.min(820, Math.max(160, v.width - 24)) + 'px', 'important');
    document.body.style.setProperty('--ia-preview-top', (toolbar.offsetHeight + 24) + 'px');
  }
  function close() {
    if (!toolbar) return;
    window.visualViewport?.removeEventListener('resize', positionToolbar);
    window.visualViewport?.removeEventListener('scroll', positionToolbar);
    toolbar.remove(); screenStyle.remove();
    document.getElementById('ia-print-assistant-hide')?.remove();
    document.body.classList.remove('ia-print-preview-active');
    document.body.style.removeProperty('--ia-preview-top');
    toolbar = screenStyle = null;
    if (previousFocus?.isConnected) previousFocus.focus({preventScroll:true});
    if (oldScroll) window.scrollTo(oldScroll.x,oldScroll.y);
  }
  function nativePrint() {
    // Keep this call synchronous with the user's click: Android Chrome can reject
    // delayed print requests. Native app WebViews may supply their own print bridge.
    try {
      if (typeof window.print !== 'function') throw new Error('Print unavailable');
      window.print();
    } catch (_) {
      if (toolbar) toolbar.querySelector('[role=status]').textContent =
        'The browser could not open printing. Use the browser menu → Print or check the phone’s print service.';
    }
  }
  function request() {
    preview();
    nativePrint();
  }
  window.InstituteAxisPrint = {request, preview, close};
  document.addEventListener('click', event => {
    const control = event.target.closest?.('button, a, input[type=button]');
    if (!control || control.disabled || control.closest('#ia-print-assistant')) return;
    const handler = (control.getAttribute('onclick') || '').trim();
    if (!/^window\.print\(\s*\)\s*;?$/.test(handler) && !control.hasAttribute('data-print')) return;
    event.preventDefault(); event.stopImmediatePropagation();
    request();
  }, true);
})();
