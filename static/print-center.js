/* A print click opens the browser's own print dialog directly. No app preview or
   duplicate print button. Numeric cells retain their whole value in screen and print. */
(() => {
  'use strict';
  if (window.InstituteAxisPrint) return;
  const navigationKey = 'ia:explicit-print-navigation';
  const numeric = value => {
    const text = String(value || '').trim().replace(/[\u00a0\u202f]/g,' ');
    return /^(?:\(|[+\-−])?\s*(?:(?:Rs\.?|PKR|₨)\s*)?\p{Nd}+(?:(?:[, ]\p{Nd}{2,3})+)?(?:\.\p{Nd}+)?(?:\s*(?:%|PKR|Rs\.?|روپے))?\)?$/iu.test(text);
  };
  function markCell(cell) {
    if (!cell?.matches('td,th')) return;
    const isNumber = numeric(cell.textContent);
    const total = cell.querySelector('.report-total-box strong');
    cell.classList.toggle('ia-numeric-cell', isNumber || Boolean(total && numeric(total.textContent)));
    if (total) total.classList.toggle('ia-numeric-value', numeric(total.textContent));
  }
  function scan(root = document) {
    if (root.matches?.('td,th')) markCell(root);
    else root.querySelectorAll?.('td,th').forEach(markCell);
  }
  const styles = document.createElement('style');
  styles.setAttribute('data-ia-numeric-style','');
  styles.textContent = `
    html body table :is(td,th).ia-numeric-cell.ia-numeric-cell.ia-numeric-cell,
    html body table :is(td,th).ia-numeric-cell.ia-numeric-cell.ia-numeric-cell :is(strong,b,span),
    html body table .ia-numeric-value.ia-numeric-value.ia-numeric-value {
      white-space:nowrap!important;overflow-wrap:normal!important;word-break:normal!important;
      hyphens:none!important;font-variant-numeric:tabular-nums;
    }
    html body table .ia-numeric-cell .report-total-box {min-width:max-content}
    @media print {
      html body .report-table-output table .ia-numeric-cell .report-total-box {padding:2px 3px!important}
      html body .report-table-output table .ia-numeric-cell .report-total-box strong {font-size:1em}
    }
  `;
  document.head.append(styles);
  function request() {
    scan();
    // Synchronous call preserves the user's click gesture, including native app print bridges.
    try { window.print(); }
    catch (_) { window.alert('Printing is unavailable. Check your browser or device print service.'); }
  }
  window.InstituteAxisPrint = {request};
  const keyFor = url => { const u = new URL(url, location.href); u.searchParams.sort(); return u.pathname + u.search; };
  function isPrintNavigation(url) {
    return url.origin === location.origin &&
      (url.searchParams.get('print') === '1' || url.searchParams.has('reminder_print'));
  }
  document.addEventListener('click', event => {
    const control = event.target.closest?.('button, a, input[type=button]');
    if (!control || control.disabled) return;
    const handler = (control.getAttribute('onclick') || '').trim();
    if (/^window\.print\(\s*\)\s*;?$/.test(handler) || control.hasAttribute('data-print')) {
      event.preventDefault(); event.stopImmediatePropagation(); request(); return;
    }
    // Some reports fetch a complete print document via a GET link. Remember
    // the explicit click and consume once after navigation; reload never prints.
    if (control.matches('a[href]') && !event.ctrlKey && !event.metaKey && !event.shiftKey &&
        (!control.target || control.target === '_self')) {
      const url = new URL(control.href,location.href);
      if (isPrintNavigation(url)) {
        try { sessionStorage.setItem(navigationKey, JSON.stringify({url:keyFor(url),time:Date.now()})); } catch (_) {}
      }
    }
  }, true);
  scan();
  if (document.body) {
    const observer = new MutationObserver(changes => {
      const cells = new Set();
      for (const change of changes) {
        const parent = change.target.nodeType === 1 ? change.target : change.target.parentElement;
        const cell = parent?.closest('td,th');
        if (cell) cells.add(cell);
        for (const node of change.addedNodes) if (node.nodeType === 1) scan(node);
      }
      cells.forEach(markCell);
    });
    observer.observe(document.body, {subtree:true,childList:true,characterData:true});
  }
  window.addEventListener('beforeprint', () => scan());
  function printOnceAfterNavigation() {
    let pending;
    try {
      pending = JSON.parse(sessionStorage.getItem(navigationKey));
      sessionStorage.removeItem(navigationKey);
    } catch (_) {}
    if (pending?.url === keyFor(location.href) && Date.now()-pending.time < 60000) request();
  }
  if (document.readyState === 'complete') printOnceAfterNavigation();
  else window.addEventListener('load', printOnceAfterNavigation, {once:true});
})();
