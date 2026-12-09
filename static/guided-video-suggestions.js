(() => {
  const form = document.querySelector('[data-guide-search]');
  if (!form) return;
  const input = form.querySelector('#guide-query');
  const panel = form.querySelector('#video-suggestions');
  const status = form.querySelector('[data-guide-status]');
  let timer;
  let pending;

  function close() {
    clearTimeout(timer);
    pending?.abort();
    pending = null;
    panel.hidden = true;
    panel.replaceChildren();
    status.textContent = '';
  }

  function create(tag, text, className) {
    const el = document.createElement(tag);
    if (text) el.textContent = text;
    if (className) el.className = className;
    return el;
  }

  function draw(data) {
    const count = data.matches.length;
    if (data.guide) {
      const note = create('p', 'No exact video is indexed for this task. ');
      const link = create('a', data.guide.title);
      link.href = data.guide.url;
      note.append(link);
      panel.append(note);
    }
    if (count) {
      panel.append(create('h2', data.related ? 'Related videos' : 'Suggested videos'));
      const list = create('ul', '', 'guide-list');
      for (const match of data.matches) {
        const li = create('li');
        const link = create('a', '', 'guide-lesson');
        link.href = match.url;
        link.target = '_blank';
        link.rel = 'noopener noreferrer';
        const details = create('span', '', 'guide-lesson-text');
        details.append(create('strong', match.title), create('small', match.module + ' · Watch on YouTube'));
        link.append(details);
        li.append(link);
        list.append(li);
      }
      panel.append(list);
    }
    if (!count && !data.guide) {
      panel.append(create('p', 'No suggestions for this phrase. Try a task or topic.', 'muted'));
    }
    panel.hidden = false;
    status.textContent = count ? count + (data.related ? ' related' : ' suggested') + (count === 1 ? ' video.' : ' videos.')
      : data.guide ? 'Written guide available.' : 'No video suggestions.';
  }

  function schedule() {
    close();
    const q = input.value;
    if (q.trim().length < 2) return;
    timer = setTimeout(async () => {
      const controller = new AbortController();
      pending = controller;
      const url = new URL(form.dataset.guideSearch, location.href);
      url.searchParams.set('q', q);
      try {
        const response = await fetch(url, {signal: controller.signal, headers: {'Accept': 'application/json'}});
        if (!response.ok || !response.headers.get('Content-Type')?.includes('application/json')) return;
        const data = await response.json();
        if (!controller.signal.aborted && input.value === q) draw(data);
      } catch {
        // The ordinary Search button still works if suggestions are unavailable.
      } finally {
        if (pending === controller) pending = null;
      }
    }, 180);
  }

  input.addEventListener('input', event => { if (!event.isComposing) schedule(); });
  input.addEventListener('compositionend', schedule);
  form.addEventListener('submit', close);
  form.addEventListener('focusout', event => {
    if (event.relatedTarget && !form.contains(event.relatedTarget)) close();
  });
  document.addEventListener('pointerdown', event => {
    if (!form.contains(event.target)) close();
  });
  form.addEventListener('keydown', event => {
    if (event.isComposing || panel.hidden) return;
    if (event.key === 'Escape') {
      event.preventDefault();
      close();
      input.focus();
    } else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      const links = [...panel.querySelectorAll('a')];
      const index = links.indexOf(event.target);
      if (!links.length || (event.target !== input && index < 0)) return;
      event.preventDefault();
      if (event.target === input) (event.key === 'ArrowDown' ? links[0] : links.at(-1)).focus();
      else (links[index + (event.key === 'ArrowDown' ? 1 : -1)] ?? input).focus();
    }
  });
})();
