const feePaymentCurrency = new Intl.NumberFormat('en-PK', {maximumFractionDigits: 2});
function formatFeePayment(paisa) {
  return 'Rs. ' + feePaymentCurrency.format(paisa / 100);
}

for (const preview of document.querySelectorAll('[data-direct-payment-preview]')) {
  const amount = preview.closest('form').elements.namedItem(preview.dataset.directPaymentPreview);
  const heads = [...preview.querySelectorAll('[data-head-balance]')];
  const totalOutstanding = heads.reduce((total, row) => total + Number(row.dataset.headBalance), 0);

  function updateBreakdown() {
    const valid = amount.validity.valid;
    const payment = Math.round((amount.valueAsNumber || 0) * 100);
    let unallocated = payment;
    for (const row of heads) {
      const balance = Number(row.dataset.headBalance);
      const applied = Math.min(Math.max(0, balance), unallocated);
      unallocated -= applied;
      row.querySelector('[data-preview-paid]').textContent = valid ? formatFeePayment(applied) : '—';
      row.querySelector('[data-preview-remaining]').textContent = valid ? formatFeePayment(balance - applied) : '—';
    }
    const applied = payment - unallocated;
    preview.querySelector('[data-preview-total-paid]').textContent = valid ? formatFeePayment(applied) : '—';
    preview.querySelector('[data-preview-total-remaining]').textContent = valid ? formatFeePayment(totalOutstanding - applied) : '—';
  }

  amount.addEventListener('input', updateBreakdown);
  window.addEventListener('pageshow', updateBreakdown);
  updateBreakdown();
}
