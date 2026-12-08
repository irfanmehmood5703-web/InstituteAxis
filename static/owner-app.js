'use strict';
for(const button of document.querySelectorAll('[data-open]'))button.addEventListener('click',()=>document.getElementById(button.dataset.open).showModal());
for(const button of document.querySelectorAll('[data-close]'))button.addEventListener('click',()=>button.closest('dialog').close());
for(const input of document.querySelectorAll('[data-submit-month]'))input.addEventListener('change',()=>input.form.requestSubmit());
const favourites = document.querySelector('[data-favourites]');
if (favourites) {
  const groups = Array.from(document.querySelectorAll('.report-library .report-group'));
  const empty = document.querySelector('[data-empty-favourites]');
  favourites.addEventListener('click', () => {
    const active = favourites.getAttribute('aria-pressed') !== 'true';
    favourites.setAttribute('aria-pressed', String(active));
    favourites.querySelector('span').textContent = active ? 'Show all reports' : 'Favourites';
    for (const group of groups) {
      for (const item of group.querySelectorAll('[data-favourite]')) {
        item.hidden = active && item.dataset.favourite !== 'yes';
      }
      group.hidden = active && !group.querySelector('[data-favourite="yes"]');
    }
    if (empty) empty.hidden = !active || groups.some(group => !group.hidden);
  });
}
const read=document.querySelector('[data-read-notices]');if(read)read.addEventListener('click',async()=>{const items=Array.from(document.querySelectorAll('[data-notice-key]')).map(el=>({key:el.dataset.noticeKey,revision:el.dataset.noticeRevision}));read.disabled=true;try{const response=await fetch(read.dataset.url,{method:'POST',body:new URLSearchParams({_csrf:read.dataset.csrf,items:JSON.stringify(items)})});if(!response.ok)throw Error();location.reload();}catch{document.querySelector('[data-status]').textContent='Could not update notifications. Refresh and try again.';read.disabled=false;}});
const refreshed = Date.now();
window.addEventListener('schoolflow:resume', () => {
  // Android can resume as the speech activity delivers its editable transcript.
  if (document.body.dataset.view === 'ask-reports') return;
  if (Date.now() - refreshed > 60000 && !document.querySelector('dialog[open], [data-tool-frame]')
      && !['INPUT', 'TEXTAREA', 'SELECT'].includes(document.activeElement?.tagName)) location.reload();
});
for(const frame of document.querySelectorAll('[data-tool-frame]:not([data-assistant-frame])'))frame.addEventListener('load',()=>{try{const doc=frame.contentDocument;const resize=()=>frame.style.height=Math.max(500,doc.documentElement.scrollHeight)+'px';resize();new ResizeObserver(resize).observe(doc.body);}catch{/* Authentication and same-origin policy remain authoritative. */}});

// Reports can contain different datasets and layouts. Reuse the authorized
// source page and excerpt only visible data cells, never its controls or HTML.
const initializedReportSources = new WeakSet();
function mountReportSources(root) {
  for (const source of root.querySelectorAll('[data-report-source]')) {
    if (initializedReportSources.has(source)) continue;
    initializedReportSources.add(source);
    const frame = source.querySelector('iframe');
    const status = source.querySelector('[data-source-status]');
    const excerpt = source.querySelector('[data-source-excerpt]');
    const expand = source.querySelector('[data-source-expand]');
    const urdu = source.lang === 'ur';
    const unavailable = urdu ? 'یہ رپورٹ یہاں نہیں کھل سکی۔ نیچے سے اصل رپورٹ کھولیں۔'
      : 'This report could not load here. Open the source report below.';
    function readSource(event) {
      try {
        const doc = frame.contentDocument;
        if (!doc?.URL || doc.URL === 'about:blank') {
          if (event) throw new Error('source unavailable');
          return;
        }
        const url = new URL(doc.URL);
        const main = doc.querySelector('main');
        if (url.origin !== location.origin || !/^\/(workspace|records|owner-app)(\/|$)/.test(url.pathname)
            || !main || !doc.querySelector('meta[name="schoolflow-document"]')) throw new Error('source unavailable');
        status.hidden = true;
        excerpt.replaceChildren();
        for (const original of [...main.querySelectorAll('table')].slice(0, 8)) {
          if (excerpt.childElementCount >= 2) break;
          if (!original.getClientRects().length || original.tHead?.rows.length !== 1) continue;
          const headers = [...original.tHead.rows[0].cells];
          if (headers.length < 2 || headers.length > 20 || headers.some(cell => cell.colSpan !== 1)) continue;
          const columns = headers.map(cell => cell.innerText.trim()).map((value, index) => [value, index]).filter(
            ([label]) => label && !/^(actions?|select|edit|delete|print|عمل|کارروائی)$/i.test(label)
          );
          if (columns.length < 2) continue;
          const rows = [...original.tBodies].flatMap(body => [...body.rows])
            .filter(row => row.getClientRects().length && row.cells.length === headers.length &&
              [...row.cells].every(cell => cell.colSpan === 1 && cell.rowSpan === 1)).slice(0, 6);
          if (!rows.length) continue;
          const wrapper = document.createElement('div');
          wrapper.className = 'report-table';
          wrapper.tabIndex = 0;
          wrapper.setAttribute('aria-label', urdu ? 'اصل رپورٹ کی ابتدائی سطریں' : 'Preview rows from source report');
          const table = document.createElement('table');
          const line = values => {
            const row = document.createElement('tr');
            for (const value of values) {
              const cell = document.createElement('td');
              const bdi = document.createElement('bdi');
              bdi.textContent = value.slice(0, 240);
              cell.append(bdi);
              row.append(cell);
            }
            return row;
          };
          const head = table.createTHead().insertRow();
          for (const [label] of columns) {
            const cell = document.createElement('th');
            cell.scope = 'col';
            cell.textContent = label;
            head.append(cell);
          }
          const body = table.createTBody();
          for (const row of rows) body.append(line(columns.map(([, index]) => row.cells[index].innerText.trim())));
          wrapper.append(table);
          excerpt.append(wrapper);
        }
        if (excerpt.childElementCount) {
          const caption = document.createElement('p');
          caption.className = 'muted small';
          caption.textContent = urdu ? 'اصل رپورٹ کی ابتدائی سطریں' : 'First rows from the saved report';
          excerpt.prepend(caption);
          excerpt.hidden = false;
          expand.hidden = false;
          frame.hidden = true;
        }
      } catch {
        status.textContent = unavailable;
        status.hidden = false;
        frame.hidden = true;
      }
    }
    expand.addEventListener('click', () => {
      frame.hidden = !frame.hidden;
      expand.textContent = frame.hidden ? (urdu ? 'مکمل رپورٹ یہیں دکھائیں' : 'Show the full report here')
        : (urdu ? 'مکمل رپورٹ چھپائیں' : 'Hide the full report');
    });
    frame.addEventListener('load', readSource);
    if (frame.contentDocument?.URL) readSource();
  }
}
mountReportSources(document);

const dictation = document.querySelector('[data-report-dictation]');
if (dictation) {
  const input = document.getElementById('report-question');
  const language = document.getElementById('report-speech-language');
  const speak = dictation.querySelector('[data-report-speak]');
  const status = dictation.querySelector('[data-report-voice-status]');
  const form = input.form;
  const answer = document.getElementById('report-answer');
  const ask = form.querySelector('button[type="submit"]');
  const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  let active = false;

  // Once the question changes, a card from a prior question is not its answer.
  input.addEventListener('input', () => { answer.hidden = true; });

  function setListening(listening) {
    active = listening;
    speak.disabled = listening;
    language.disabled = listening;
  }

  async function finish(transcript, message) {
    setListening(false);
    if (!transcript?.trim()) {
      status.textContent = message || 'No speech was captured. Try again or type your question.';
      return;
    }
    input.value = transcript.trim().slice(0, input.maxLength);
    answer.hidden = true;
    status.textContent = 'Getting your report…';
    ask.disabled = speak.disabled = language.disabled = true;
    try {
      const response = await fetch(form.action, {
        method: 'POST',
        body: new URLSearchParams(new FormData(form)),
      });
      if (!response.ok) throw new Error('Report request failed');
      const html = new DOMParser().parseFromString(await response.text(), 'text/html');
      const result = html.querySelector('#report-answer .report-answer');
      const thread = html.querySelector('[data-report-thread]');
      if (!result) throw new Error('No report answer was returned');
      const returnedForm = html.querySelector('#report-question')?.form;
      if (returnedForm && ['campus', 'month'].some(key =>
          returnedForm.elements.namedItem(key)?.value !== form.elements.namedItem(key)?.value)) {
        // A spoken campus switch must refresh the header and the real form.
        // Otherwise the next typed question would post to the old campus.
        window.location.assign(response.url);
        return;
      }
      answer.replaceChildren(result);
      answer.hidden = false;
      mountReportSources(answer);
      if (thread) form.querySelector('[data-report-thread]')?.replaceChildren(...thread.childNodes);
      history.replaceState(history.state, '', response.url);
      status.textContent = '';
      answer.focus({preventScroll: true});
      answer.scrollIntoView({block: 'center'});
    } catch {
      status.textContent = 'Could not load the report. Tap Ask to try again.';
    } finally {
      ask.disabled = speak.disabled = language.disabled = false;
    }
  }

  function keyboardDictation() {
    setListening(false);
    status.textContent = 'Use your keyboard’s microphone to dictate, or type your question.';
    input.focus();
  }

  window.addEventListener('schoolflow:report-dictation-result', event => {
    if (active) finish(event.detail);
  });
  speak.addEventListener('click', () => {
    if (active) return;
    if (!document.body.hasAttribute('data-native-report-dictation') && !SpeechRecognition) {
      keyboardDictation();
      return;
    }
    status.textContent = 'Listening through your device’s speech service…';
    setListening(true);
    if (document.body.hasAttribute('data-native-report-dictation')) {
      if (window.prompt('schoolflow:report-dictation', language.value) !== 'started') keyboardDictation();
      return;
    }
    try {
      const recognition = new SpeechRecognition();
      recognition.lang = language.value;
      let transcript = '';
      let error = '';
      recognition.onresult = event => { transcript = event.results[0][0].transcript; };
      recognition.onerror = () => {
        error = 'Dictation is unavailable. Check microphone access or type your question.';
      };
      recognition.onend = () => finish(transcript, error);
      recognition.start();
    } catch {
      keyboardDictation();
    }
  });
  dictation.hidden = false;
}
