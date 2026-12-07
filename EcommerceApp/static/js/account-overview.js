document.querySelector('[data-account-dash]')?.addEventListener('click', event => {
    if (event.target.closest('[data-confirm-logout]') && !window.confirm('Želite li se odjaviti?')) {
        event.preventDefault();
    }
});

const club = document.querySelector('[data-moj-klub]');
if (club) {
    club.addEventListener('click', event => {
        const open = event.target.closest('[data-club-open]');
        if (open) {
            document.getElementById(open.dataset.clubOpen)?.showModal();
        }
        const theme = event.target.closest('[data-club-theme]');
        if (theme) {
            const light = club.toggleAttribute('data-light');
            theme.setAttribute('aria-pressed', String(light));
            theme.textContent = light ? 'Tamna tema' : 'Svijetla tema';
        }
        const demo = event.target.closest('[data-club-demo]');
        if (!demo) return;
        const status = demo.querySelector('[data-demo-status]');
        const tier = event.target.closest('[data-demo-tier]');
        if (tier) {
            demo.querySelectorAll('[data-demo-tier]').forEach(button => {
                button.setAttribute('aria-pressed', String(button === tier));
            });
            status.textContent = tier.dataset.demoTier === 'PLUS'
                ? 'PLUS · 1 KM = 1,5 zvjezdice'
                : 'START · 1 KM = 1 zvjezdica';
        }
        if (event.target.closest('[data-demo-reward]')) {
            status.textContent = 'Probni kupon je aktiviran ✓';
        }
    });
}
