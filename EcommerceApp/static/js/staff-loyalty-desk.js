(() => {
    'use strict';

    const desk = document.querySelector('[data-loyalty-desk]');
    if (!desk) return;
    const filter = desk.querySelector('[data-loyalty-filter]');
    const dialog = document.querySelector('[data-profile-dialog]');
    const profileBody = dialog.querySelector('[data-profile-body]');
    const issue = desk.querySelector('#loyNewForm');
    const issued = desk.querySelector('[data-issued]');
    const closeButton = dialog.querySelector('[data-close-profile]');
    let filterTimer;
    let pendingFilter;
    let pendingProfile;
    let savingPurchase = false;
    const evidencija = desk.querySelector('[data-evidencija-dialog]');
    let evidencijaDirty = false;

    for (const type of ['gesturestart', 'gesturechange', 'gestureend']) {
        document.addEventListener(type, event => event.preventDefault(), {passive: false});
    }

    function feedback(element, message) {
        element.textContent = message;
        element.hidden = !message;
    }

    function popupUrl(href) {
        const url = new URL(href, location.href);
        if (url.origin !== location.origin) throw new Error('Neispravna putanja profila.');
        url.searchParams.set('popup', '1');
        return url;
    }

    async function readHtml(url, options = {}) {
        const headers = {'X-Loyalty-Partial': '1', ...(options.headers || {})};
        const response = await fetch(url, {...options, headers, cache: 'no-store'});
        if (!response.ok) throw new Error('Prikaz nije dostupan.');
        return new DOMParser().parseFromString(await response.text(), 'text/html');
    }

    async function readProfile(href, options) {
        const page = await readHtml(popupUrl(href), options);
        const profile = page.querySelector('[data-loyalty-profile]');
        if (!profile) throw new Error('Profil kupca trenutno nije dostupan.');
        return profile;
    }

    function filterUrl() {
        const url = new URL(filter.action);
        url.search = new URLSearchParams(new FormData(filter)).toString();
        return url;
    }

    async function refreshResults(url) {
        clearTimeout(filterTimer);
        pendingFilter?.abort();
        const controller = new AbortController();
        pendingFilter = controller;
        const results = desk.querySelector('[data-loyalty-results]');
        const error = desk.querySelector('[data-filter-error]');
        results.setAttribute('aria-busy', 'true');
        feedback(error, '');
        try {
            const page = await readHtml(url, {signal: controller.signal});
            const updated = page.querySelector('[data-loyalty-results]');
            if (!updated) throw new Error('Rezultati trenutno nisu dostupni.');
            if (controller.signal.aborted) return;
            results.replaceChildren(...updated.childNodes);
            const total = desk.querySelector('[data-loyalty-total]');
            const updatedTotal = page.querySelector('[data-loyalty-total]');
            if (total && updatedTotal) total.replaceChildren(...updatedTotal.childNodes);
            history.replaceState(history.state, '', url);
        } catch (errorResponse) {
            if (!controller.signal.aborted) feedback(error, 'Pretraga trenutno nije dostupna. Pokušajte ponovo.');
        } finally {
            if (pendingFilter === controller) results.removeAttribute('aria-busy');
        }
    }

    if (filter) {
        filter.addEventListener('submit', event => {
            event.preventDefault();
            refreshResults(filterUrl());
        });
        filter.addEventListener('input', event => {
            if (event.target.type !== 'search') return;
            clearTimeout(filterTimer);
            pendingFilter?.abort();
            filterTimer = setTimeout(() => refreshResults(filterUrl()), 240);
        });
        filter.addEventListener('change', event => {
            if (event.target.tagName === 'SELECT') refreshResults(filterUrl());
        });
    }

    async function openProfile(href) {
        pendingProfile?.abort();
        const controller = new AbortController();
        pendingProfile = controller;
        // Moj Klub · član (pogled=clan) koristi isti prozor, ali izgled i naslov člana.
        const clanView = /[?&]pogled=clan\b/.test(href);
        if (!dialog.dataset.baseTitle) dialog.dataset.baseTitle = dialog.querySelector('.ld-dialog-head h2')?.textContent || '';
        if (!dialog.dataset.baseClan) dialog.dataset.baseClan = dialog.classList.contains('mk-clan-dialog') ? '1' : '0';
        dialog.classList.toggle('mk-clan-dialog', clanView || dialog.dataset.baseClan === '1');
        const title = dialog.querySelector('.ld-dialog-head h2');
        if (title) title.textContent = clanView ? 'Moj Klub · član' : dialog.dataset.baseTitle;
        profileBody.textContent = 'Učitavanje profila…';
        profileBody.setAttribute('aria-busy', 'true');
        if (!dialog.open) dialog.showModal();
        dialog.scrollTop = 0;
        try {
            const profile = await readProfile(href, {signal: controller.signal});
            if (!controller.signal.aborted) profileBody.replaceChildren(profile);
        } catch (error) {
            if (!controller.signal.aborted) {
                const fallback = document.createElement('a');
                fallback.href = href;
                fallback.textContent = 'Otvori puni profil kupca';
                profileBody.replaceChildren('Profil nije učitan. ', fallback);
            }
        } finally {
            if (pendingProfile === controller) profileBody.removeAttribute('aria-busy');
        }
    }

    function closeProfile() {
        if (savingPurchase) return;
        pendingProfile?.abort();
        dialog.close();
    }

    closeButton.addEventListener('click', closeProfile);
    dialog.addEventListener('cancel', event => {
        event.preventDefault();
        closeProfile();
    });
    dialog.addEventListener('click', event => {
        if (event.target !== dialog) return;
        const box = dialog.getBoundingClientRect();
        if (event.clientX < box.left || event.clientX > box.right || event.clientY < box.top || event.clientY > box.bottom) closeProfile();
    });

    desk.addEventListener('click', event => {
        if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
        const target = event.target.closest('a[data-open-profile], a[data-loyalty-page]');
        if (!target) return;
        event.preventDefault();
        if (target.hasAttribute('data-open-profile')) openProfile(target.href);
        else refreshResults(target.href);
    });

    // Moj Klub: uživo obračun prije evidentiranja (dio do praga po START, ostatak po PLUS stopi).
    const clubNumber = new Intl.NumberFormat('bs-BA', {minimumFractionDigits: 0, maximumFractionDigits: 2});
    const clubStars = new Intl.NumberFormat('bs-BA', {minimumFractionDigits: 2, maximumFractionDigits: 2});
    dialog.addEventListener('input', event => {
        const form = event.target.closest('[data-record-purchase]');
        if (!form || event.target.name !== 'iznos') return;
        const preview = form.querySelector('[data-club-preview]');
        if (!preview) return;
        const amount = Number(event.target.value.trim().replace(',', '.'));
        preview.classList.remove('is-cross');
        if (!(amount > 0)) {
            preview.textContent = 'Upišite iznos za obračun Nivo bodova i zvjezdica.';
            return;
        }
        const points = Number(form.dataset.clubPoints) || 0;
        const threshold = Number(form.dataset.clubThreshold) || 0;
        const startPart = Math.max(0, Math.min(amount, threshold - points));
        const stars = Math.round((startPart * Number(form.dataset.clubStartRate) + (amount - startPart) * Number(form.dataset.clubPlusRate)) * 100) / 100;
        const crosses = points < threshold && points + amount >= threshold;
        preview.textContent = `+${clubNumber.format(amount)} Nivo bodova · +${clubStars.format(stars)} ★${crosses ? ' · prelazi u nivo PLUS!' : ''}`;
        preview.classList.toggle('is-cross', crosses);
    });

    dialog.addEventListener('submit', async event => {
        const form = event.target.closest('[data-record-purchase], [data-reset-points]');
        if (!form || event.defaultPrevented) return;
        event.preventDefault();
        if (savingPurchase) return;
        const resetting = form.hasAttribute('data-reset-points');
        const error = form.querySelector('[data-purchase-error], [data-reset-error]');
        const amountInput = form.elements.iznos;
        const amount = amountInput?.value.trim().replace(',', '.');
        if (!resetting && (!/^\d{1,10}(?:\.\d{1,2})?$/.test(amount) || Number(amount) <= 0)) {
            feedback(error, 'Unesite ispravan iznos.');
            amountInput.focus();
            return;
        }
        feedback(error, '');
        const body = new FormData(form);
        if (!resetting) body.set('iznos', amount);
        const submit = form.querySelector('[type=submit]');
        savingPurchase = submit.disabled = closeButton.disabled = true;
        try {
            // The hidden "action" field shadows the form.action property.
            const profile = await readProfile(form.getAttribute('action'), {method: 'POST', body});
            if (resetting) {
                if (profile.querySelector('[data-reset-rejected]')) {
                    profileBody.replaceChildren(profile);
                    profileBody.querySelector('[name=reset_password]')?.focus();
                    return;
                }
                if (!profile.querySelector('[data-points-reset]')) throw new Error('Reset nije potvrđen.');
                evidencijaDirty = true;
                profileBody.replaceChildren(profile);
                profileBody.querySelector('[data-reset-points] button')?.focus();
                if (filter) refreshResults(filterUrl());
                return;
            }
            const saved = profile.querySelector('[data-purchase-saved]');
            const viber = profile.querySelector('[data-purchase-viber]');
            if (!saved) profile.querySelector('[name=iznos]').value = amountInput.value;
            if (saved) evidencijaDirty = true;
            profileBody.replaceChildren(profile);
            if (saved && filter) refreshResults(filterUrl());
            if (saved && viber) {
                try { window.location.assign(viber.href); } catch (_) { /* The manual link remains available. */ }
            }
        } catch (exception) {
            feedback(error, resetting
                ? 'Nije moguće potvrditi reset. Ponovo otvorite karticu i provjerite stanje poena.'
                : 'Nije moguće potvrditi upis. Provjerite listu kupovina prije ponovnog unosa.');
        } finally {
            savingPurchase = submit.disabled = closeButton.disabled = false;
        }
    });

    // Moj Klub prozor člana: lični podaci, Nivo bodovi i korekcija zvjezdica bez napuštanja prozora.
    dialog.addEventListener('submit', async event => {
        const form = event.target.closest('[data-popup-form]');
        if (!form || event.defaultPrevented) return;
        event.preventDefault();
        if (savingPurchase) return;
        if (form.hasAttribute('data-confirm-twice') && !form.dataset.armed) {
            const button = form.querySelector('[type=submit]');
            const label = button.textContent;
            form.dataset.armed = '1';
            button.textContent = form.dataset.confirmLabel || 'Potvrdi brisanje';
            setTimeout(() => { delete form.dataset.armed; button.textContent = label; }, 4000);
            return;
        }
        const body = new FormData(form);
        if (event.submitter?.name) body.set(event.submitter.name, event.submitter.value);
        const buttons = [...form.querySelectorAll('[type=submit]')];
        savingPurchase = closeButton.disabled = true;
        buttons.forEach(button => { button.disabled = true; });
        try {
            const profile = await readProfile(form.getAttribute('action'), {method: 'POST', body});
            evidencijaDirty = true;
            profileBody.replaceChildren(profile);
            profileBody.querySelector('[data-mk-message]')?.scrollIntoView({block: 'nearest'});
            if (filter) refreshResults(filterUrl());
        } catch (exception) {
            const note = document.createElement('p');
            note.className = 'ld-message ld-error';
            note.textContent = 'Promjena nije sačuvana. Pokušajte ponovo.';
            form.append(note);
        } finally {
            savingPurchase = closeButton.disabled = false;
            buttons.forEach(button => { button.disabled = false; });
        }
    });
    dialog.addEventListener('click', event => {
        const focus = event.target.closest('[data-mk-focus]');
        if (focus) {
            const input = profileBody.querySelector(focus.dataset.mkFocus);
            input?.scrollIntoView({block: 'center', behavior: 'smooth'});
            input?.focus({preventScroll: true});
        }
        if (event.target.closest('[data-close-profile-inline]')) closeProfile();
    });

    if (evidencija) {
        const search = evidencija.querySelector('input[type=search]');
        const openEvidencija = () => {
            if (!evidencija.open) evidencija.showModal();
            search?.focus();
            search?.select();
        };
        const closeEvidencija = () => {
            if (savingPurchase) return;
            evidencija.close();
            const overview = new URL(location.pathname, location.href);
            if (evidencijaDirty) location.assign(overview);  // osvježi brojke u Pregledu
            else history.replaceState(history.state, '', overview);
        };
        desk.querySelectorAll('[data-evidencija-open]').forEach(button => button.addEventListener('click', openEvidencija));
        evidencija.querySelector('[data-evidencija-close]').addEventListener('click', closeEvidencija);
        evidencija.addEventListener('cancel', event => {
            event.preventDefault();
            closeEvidencija();
        });
        evidencija.addEventListener('click', event => {
            if (event.target !== evidencija) return;
            const box = evidencija.getBoundingClientRect();
            if (event.clientX < box.left || event.clientX > box.right || event.clientY < box.top || event.clientY > box.bottom) closeEvidencija();
        });
        if (evidencija.hasAttribute('data-autoopen')) openEvidencija();
    }

    if (issue) {
        const fullName = issue.elements.ime_prezime;
        const foreign = issue.elements.strani;
        const phone = issue.elements.telefon;
        const error = issue.querySelector('[data-issue-error]');
        const submit = issue.querySelector('[type=submit]');

        function updatePhone() {
            phone.maxLength = foreign.checked ? 16 : 10;
            phone.pattern = foreign.checked ? '[0-9]{8,16}' : '06[0-9]{7,8}';
            phone.placeholder = foreign.checked ? '00381…' : '061234567';
        }
        foreign.addEventListener('change', updatePhone);
        fullName.addEventListener('input', () => fullName.setCustomValidity(''));
        fullName.addEventListener('invalid', () => {
            if (!fullName.value.trim()) feedback(error, 'Unesite ime i prezime.');
        });

        issue.addEventListener('submit', async event => {
            event.preventDefault();
            if (submit.disabled) return;
            if (fullName.value.trim().split(/\s+/).length < 2) {
                feedback(error, 'Unesite ime i prezime.');
                fullName.focus();
                return;
            }
            feedback(error, '');
            submit.disabled = true;
            let created = false;
            try {
                const response = await fetch(issue.getAttribute('action'), {
                    method: 'POST', headers: {'X-Requested-With': 'XMLHttpRequest', 'Accept': 'application/json'},
                    body: new FormData(issue),
                });
                const data = await response.json();
                if (!response.ok || !data.ok || !data.redirect) throw new Error(data.error || 'Izdavanje kartice nije uspjelo.');
                created = true;
                issue.reset();
                phone.value = '';
                updatePhone();
                const confirmation = document.createElement('p');
                confirmation.className = 'ld-message ld-success';
                confirmation.textContent = 'Kartica je uspješno izdata.';
                issued.replaceChildren(confirmation);
                issued.hidden = false;
                const profile = await readProfile(data.redirect);
                const card = profile.querySelector('[data-issued-card]');
                if (card) issued.append(card);
            } catch (exception) {
                if (!created) feedback(error, exception.message || 'Izdavanje kartice nije uspjelo.');
                else feedback(error, 'Kartica je izdata. Detalje možete otvoriti kroz pretragu kupca.');
            } finally {
                submit.disabled = false;
            }
        });
    }
})();
