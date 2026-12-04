(() => {
  const form = document.querySelector('.help-search');
  const panel = document.querySelector('[data-help-results]');
  if (!form || !panel) return;

  const input = form.querySelector('#help-q');
  const clear = form.querySelector('[data-help-clear]');
  const count = panel.querySelector('[data-help-count]');
  const articles = panel.querySelector('[data-help-articles]');
  let timer;
  let pending;

  function schedule() {
    clearTimeout(timer);
    pending?.abort();
    const query = input.value.trim();
    clear.hidden = !query;
    timer = setTimeout(async () => {
      const controller = new AbortController();
      pending = controller;
      panel.setAttribute('aria-busy', 'true');

      const url = new URL(form.action);
      url.search = new URLSearchParams(new FormData(form));
      if (query) url.searchParams.set('q', query);
      else url.searchParams.delete('q');
      const fragmentUrl = new URL(url);
      fragmentUrl.searchParams.set('fragment', 'results');

      try {
        const response = await fetch(fragmentUrl, {signal: controller.signal});
        if (!response.ok) throw new Error('Help search unavailable');
        const fragment = new DOMParser().parseFromString(await response.text(), 'text/html');
        if (controller.signal.aborted) return;
        const nextCount = fragment.querySelector('[data-help-count]');
        const nextArticles = fragment.querySelector('[data-help-articles]');
        if (!nextCount || !nextArticles) throw new Error('Help search unavailable');
        articles.replaceChildren(...nextArticles.childNodes);
        articles.scrollTop = 0;
        count.textContent = nextCount.textContent;
        history.replaceState(history.state, '', url);
        for (const category of document.querySelectorAll('.help-categories a')) {
          const categoryUrl = new URL(category.href);
          if (query) categoryUrl.searchParams.set('q', query);
          else categoryUrl.searchParams.delete('q');
          category.href = categoryUrl.href;
        }
      } catch {
        if (!controller.signal.aborted) count.textContent = 'Live results are unavailable. Select Search to try again.';
      } finally {
        if (pending === controller) panel.removeAttribute('aria-busy');
      }
    }, 180);
  }

  input.addEventListener('input', event => { if (!event.isComposing) schedule(); });
  input.addEventListener('compositionend', schedule);
})();
