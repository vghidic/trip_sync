const copyButton = document.querySelector('[data-copy-link]');
const linkField = document.querySelector('#share-link');
const copyStatus = document.querySelector('[data-copy-status]');

if (copyButton && linkField && copyStatus) {
  copyButton.addEventListener('click', async () => {
    if (!navigator.clipboard || !navigator.clipboard.writeText) {
      linkField.select();
      copyStatus.textContent = 'Clipboard access is unavailable. Copy the selected link manually.';
      return;
    }

    try {
      await navigator.clipboard.writeText(linkField.value);
      copyStatus.textContent = 'Link copied to clipboard.';
    } catch {
      linkField.select();
      copyStatus.textContent = 'Could not copy automatically. Copy the selected link manually.';
    }
  });
}
