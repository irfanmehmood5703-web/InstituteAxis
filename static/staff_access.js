(() => {
  const modules = [...document.querySelectorAll('[data-permission-module]')];
  document.querySelector('[data-permission-expand]')?.addEventListener('click', () => modules.forEach(m => m.open = true));
  document.querySelector('[data-permission-collapse]')?.addEventListener('click', () => modules.forEach(m => m.open = false));
  const search = document.querySelector('[data-permission-search]');
  const searchText = value => value.toLowerCase().trim().replace(/\bstudents\s+fees\b/g, 'student fees');
  const searchableModules = modules.map(module => ({
    module,
    text: searchText(module.textContent.replace(/\s+/g, ' '))
  }));
  let previouslyOpen;
  search?.addEventListener('input', () => {
    const value = searchText(search.value);
    if (value && !previouslyOpen) previouslyOpen = new Set(modules.filter(module => module.open));
    for (const {module, text} of searchableModules) {
      module.hidden = Boolean(value) && !text.includes(value);
      if (value) module.open = !module.hidden;
      else if (previouslyOpen) module.open = previouslyOpen.has(module);
    }
    if (!value) previouslyOpen = undefined;
  });
  search?.addEventListener('keydown', event => {
    if (event.key === 'Enter' && !event.isComposing) event.preventDefault();
  });
  document.querySelectorAll('[data-permission-campus]').forEach(button => button.addEventListener('click', () => {
    const boxes = [...button.closest('details').querySelectorAll('input[type=checkbox]')].filter(box => box.value === button.dataset.permissionCampus);
    const checked = boxes.some(box => !box.checked);
    boxes.forEach(box => box.checked = checked);
  }));
})();
