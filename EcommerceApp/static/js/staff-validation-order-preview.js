const orderPreview = document.getElementById('vo-order-preview');
const turnoverDialog = document.getElementById('vo-turnover');
document.getElementById('vo-turnover-trigger')?.addEventListener('click', () => turnoverDialog?.showModal());

if (orderPreview && typeof orderPreview.showModal === 'function') {
    const previewContent = orderPreview.querySelector('[data-vo-preview-content]');

    document.getElementById('validationOrders').addEventListener('click', event => {
        const link = event.target.closest('[data-vo-order-preview]');
        if (!link || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;

        const items = document.getElementById('vo-order-items-' + link.dataset.voOrderPreview);
        if (!items) return;

        event.preventDefault();
        previewContent.replaceChildren(items.content.cloneNode(true));
        orderPreview.showModal();
    });
}
