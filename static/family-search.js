document.querySelectorAll('select[data-family-search]').forEach(select => {
  const options = [...select.options].filter(option => !option.disabled);
  const normalize = value => value.trim().toLocaleLowerCase();
  const choices = options.map(option => ({
    option,
    label: option.textContent.trim(),
    search: normalize(option.textContent + ' ' + option.value)
  }));

  const control = document.createElement('div');
  control.className = 'family-search';
  const input = document.createElement('input');
  input.id = select.id + '-search';
  input.type = 'text';
  input.autocomplete = 'off';
  input.placeholder = 'Family number or guardian name';
  input.maxLength = 160;
  input.setAttribute('role', 'combobox');
  input.setAttribute('aria-autocomplete', 'list');
  input.setAttribute('aria-expanded', 'false');

  const list = document.createElement('ul');
  list.id = input.id + '-results';
  list.className = 'family-search-results';
  list.setAttribute('role', 'listbox');
  list.setAttribute('aria-label', 'Matching families');
  list.hidden = true;
  input.setAttribute('aria-controls', list.id);
  const status = document.createElement('span');
  status.className = 'family-search-status';
  status.setAttribute('role', 'status');
  control.append(input, list, status);
  select.after(control);

  const label = select.labels[0];
  if (label) label.htmlFor = input.id;
  for (const attribute of ['aria-invalid', 'aria-describedby']) {
    if (select.hasAttribute(attribute)) input.setAttribute(attribute, select.getAttribute(attribute));
  }
  select.hidden = true;
  const selectedLabel = () => select.value ? select.selectedOptions[0]?.textContent.trim() || '' : '';
  input.value = selectedLabel();

  let matches = [];
  let active = -1;
  function highlight(index) {
    active = index;
    input.removeAttribute('aria-activedescendant');
    [...list.children].forEach((item, i) => item.setAttribute('aria-selected', String(i === index)));
    if (index >= 0) {
      const item = list.children[index];
      input.setAttribute('aria-activedescendant', item.id);
      item.scrollIntoView({block: 'nearest'});
    }
  }

  function close() {
    list.hidden = true;
    status.textContent = '';
    input.value = selectedLabel();
    input.setAttribute('aria-expanded', 'false');
    input.removeAttribute('aria-activedescendant');
    active = -1;
  }

  function pick(choice) {
    const previous = select.value;
    select.value = choice.option.value;
    close();
    if (select.value !== previous) select.dispatchEvent(new Event('change', {bubbles: true}));
  }

  function show() {
    // A focused, unedited selection can be replaced immediately.
    const query = input.value === selectedLabel() ? '' : normalize(input.value);
    const found = choices.filter(({option, search}) =>
      option.value ? query.split(/\s+/).every(word => search.includes(word)) : !query);
    matches = found.slice(0, 12);
    list.replaceChildren(...matches.map((choice, i) => {
      const item = document.createElement('li');
      item.id = list.id + '-' + i;
      item.setAttribute('role', 'option');
      item.textContent = choice.label;
      item.addEventListener('mousedown', event => event.preventDefault());
      item.addEventListener('click', () => pick(choice));
      return item;
    }));
    highlight(-1);
    list.hidden = !matches.length;
    input.setAttribute('aria-expanded', String(matches.length > 0));
    status.textContent = !matches.length ? 'No matching families.' :
      found.length > matches.length ? 'Type more to narrow the results.' : '';
  }

  input.addEventListener('focus', () => { input.select(); show(); });
  input.addEventListener('click', () => { if (list.hidden) show(); });
  input.addEventListener('input', show);
  input.addEventListener('blur', () => {
    const clear = choices.find(({option}) => option.value === '');
    if (clear && select.form?.method === 'get' && !select.required && select.value && !input.value.trim()) {
      pick(clear);
    } else {
      close();
    }
  });
  select.addEventListener('change', close);
  input.addEventListener('keydown', event => {
    if (event.key === 'Escape') {
      if (!list.hidden || status.textContent) {
        event.preventDefault();
        close();
      }
    } else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault();
      if (list.hidden) show();
      if (!matches.length) return;
      const down = event.key === 'ArrowDown';
      highlight(active < 0 ? (down ? 0 : matches.length - 1) :
        Math.max(0, Math.min(matches.length - 1, active + (down ? 1 : -1))));
    } else if (event.key === 'Enter') {
      event.preventDefault();
      if (!list.hidden && (active >= 0 || matches.length === 1)) pick(matches[Math.max(active, 0)]);
    }
  });
});
