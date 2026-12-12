(() => {
    if (typeof DataTransfer !== 'function' || typeof Blob.prototype.arrayBuffer !== 'function') {
        return;
    }

    const maxUploadBytes = 5 * 1024 * 1024;
    document.querySelectorAll('[data-migration-upload]').forEach(form => {
        const input = form.querySelector('input[type="file"]');
        const button = form.querySelector('button[type="submit"]');
        const error = form.querySelector('[role="alert"]');

        input.addEventListener('change', () => {
            error.textContent = '';
        });

        form.addEventListener('submit', async event => {
            event.preventDefault();
            if (button.disabled) return;

            const file = input.files[0];
            if (!file || file.size > maxUploadBytes) {
                error.textContent = 'Choose a non-empty CSV or Excel file up to 5 MB.';
                return;
            }

            input.disabled = true;
            button.disabled = true;
            try {
                // Read before navigating so inaccessible files can be selected
                // again on this page. Submit a file backed by browser memory.
                const bytes = await file.arrayBuffer();
                if (!bytes.byteLength) {
                    error.textContent = 'Choose a non-empty CSV or Excel file up to 5 MB.';
                    return;
                }
                const transfer = new DataTransfer();
                transfer.items.add(new File([bytes], file.name, { type: file.type }));
                input.files = transfer.files;
            } catch {
                input.value = '';
                error.textContent = 'Could not read this file. Save it, then choose it again from Downloads.';
                return;
            } finally {
                input.disabled = false;
                button.disabled = false;
            }

            form.submit();
        });
    });
})();
