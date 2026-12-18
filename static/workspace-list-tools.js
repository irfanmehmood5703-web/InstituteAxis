for (const form of document.querySelectorAll('.admission-filter-bar:not([data-plain-filters])')) {
  const fields = [...form.querySelectorAll(':scope > .admission-filter-field')];
  const actions = form.querySelector('.admission-filter-actions');
  if (!actions || !fields.length) continue;

  if (!form.hasAttribute('aria-label')) form.setAttribute('aria-label', 'Filter records');

  const applied = new URL(location.href);
  const chips = document.createElement('ul');
  chips.className = 'schoolflow-filter-chips';
  chips.setAttribute('aria-label', 'Applied filters');
  for (const label of fields) {
    const input = label.querySelector('input[name], select[name]');
    const value = applied.searchParams.get(input.name);
    if (!value || ['size', 'sort'].includes(input.name)) continue;
    if (input.name === 'status' && document.querySelector('.student-record-views [aria-current="page"]')) continue;

    const url = new URL(applied);
    for (const key of [input.name, 'page', 'export']) url.searchParams.delete(key);
    // The student roster defaults to Enrolled when there is no explicit status.
    if (input.name === 'status' && form.getAttribute('aria-label') === 'Filter students') {
      url.searchParams.set('status', '');
    }
    const name = label.firstElementChild.textContent.trim();
    const caption = input.selectedOptions?.[0]?.textContent.trim() || value;
    const link = document.createElement('a');
    link.href = url.pathname + url.search;
    link.textContent = name + ': ' + caption + ' ×';
    link.setAttribute('aria-label', 'Remove ' + name + ' filter: ' + caption);
    const item = document.createElement('li');
    item.append(link);
    chips.append(item);
  }
  if (chips.childElementCount) form.append(chips);
}

for (const form of document.querySelectorAll('.pay-print-filters')) {
  const month = form.elements.namedItem('bill_month');
  const fromMonth = form.elements.namedItem('bill_month_from');
  const throughMonth = form.elements.namedItem('bill_month_to');
  month.addEventListener('input', () => {
    if (month.value) {
      fromMonth.value = '';
      throughMonth.value = '';
    }
  });
  for (const boundary of [fromMonth, throughMonth]) {
    boundary.addEventListener('input', () => {
      if (boundary.value) month.value = '';
    });
  }
}

const feeForm = document.querySelector('[data-challan-workspace]');
if (feeForm) {
  const columnToggle = feeForm.querySelector('.challan-column-toggle');
  if (columnToggle) {
    const columnRow = feeForm.querySelector('#challan-filter-row');
    const columnApply = feeForm.querySelector('.challan-column-apply');
    const showColumns = visible => {
      columnRow.hidden = !visible;
      columnApply.hidden = !visible;
      columnToggle.setAttribute('aria-expanded', String(visible));
    };
    columnToggle.addEventListener('click', () => showColumns(columnRow.hidden));
  }
  const checks = [...feeForm.querySelectorAll('[data-challan-balance]')];
  const review = feeForm.querySelector('[data-selected-review]');
  const count = feeForm.querySelector('[data-selected-count]');
  const balance = feeForm.querySelector('[data-selected-balance]');
  const addFine = feeForm.querySelector('[data-add-manual-fine]');
  const selectedChallans = () => checks.filter(input => input.checked && !input.disabled);
  const fineTarget = selected => selected.length === 1 ? selected[0].dataset.manualFineUrl : null;
  addFine?.addEventListener('click', () => {
    const url = fineTarget(selectedChallans());
    if (url) window.location.assign(url);
  });
  const currency = new Intl.NumberFormat('en-PK', {maximumFractionDigits: 2});
  const update = () => {
    const selected = selectedChallans();
    const remaining = selected.reduce((sum, input) => sum + Number(input.dataset.challanBalance), 0);
    count.textContent = selected.length + (selected.length === 1 ? ' challan selected' : ' challans selected');
    balance.textContent = currency.format(remaining / 100);
    review.classList.toggle('has-selection', selected.length > 0);
    if (addFine) addFine.disabled = !fineTarget(selected);
  };
  feeForm.addEventListener('change', () => queueMicrotask(update));
  window.addEventListener('pageshow', update);
  update();
}

const parentLinkCopy = document.getElementById('copy-parent-inquiry-url');
if (parentLinkCopy) {
  parentLinkCopy.addEventListener('click', async () => {
    const field = document.getElementById('parent-inquiry-url');
    const status = document.getElementById('parent-inquiry-copy-status');
    try {
      await navigator.clipboard.writeText(field.value);
      status.textContent = 'Link copied. You can now share it with parents.';
    } catch {
      field.focus();
      field.setSelectionRange(0, field.value.length);
      status.textContent = 'Link selected. Use your device’s Copy command.';
    }
  });
}
