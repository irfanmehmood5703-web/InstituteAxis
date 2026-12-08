'use strict';
(() => {
  let active = null;
  function finish(ticket, choice) {
    if (!active || active.ticket !== ticket) return;
    const {button, panel, options, status, timer} = active;
    active = null;
    clearTimeout(timer);
    button.disabled = false;
    if (!panel.isConnected) return;
    const option = Number.isInteger(choice) && choice > 0 ? options[choice - 1] : null;
    // A suggestion never runs or opens a report. Only the owner can follow
    // the existing, server-rendered links under their signed-in scope.
    status.textContent = option ? panel.dataset.suggestion : panel.dataset.unavailable;
    if (option) option.hidden = false;
  }
  document.addEventListener('click', event => {
    const button = event.target.closest?.('[data-request-owner-ai]');
    if (!button || active || !document.body.hasAttribute('data-native-owner-ai')) return;
    const panel = button.closest('[data-owner-device-ai]');
    const status = panel.querySelector('[data-owner-ai-status]');
    const options = Array.from(panel.querySelectorAll('[data-owner-ai-option]'));
    if (options.length < 2 || options.length > 8) return;
    const ticket = Array.from(crypto.getRandomValues(new Uint8Array(12)), b => b.toString(16).padStart(2, '0')).join('');
    const request = {ticket, question: panel.dataset.question, labels: options.map(a => a.textContent.trim())};
    options.forEach(option => { option.hidden = true; });
    status.textContent = panel.dataset.working;
    button.disabled = true;
    active = {ticket, panel, button, options, status, timer: setTimeout(() => finish(ticket, 0), 15000)};
    try {
      if (window.prompt('schoolflow:owner-report-ai', JSON.stringify(request)) !== 'started') finish(ticket, 0);
    } catch {
      finish(ticket, 0);
    }
  });
  window.addEventListener('schoolflow:owner-report-ai-result', event => finish(event.detail?.ticket, event.detail?.choice));
  window.addEventListener('schoolflow:pause', () => { if (active) finish(active.ticket, 0); });
})();
