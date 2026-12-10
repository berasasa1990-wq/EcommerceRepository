document.addEventListener('DOMContentLoaded', () => {
    const mainImage = document.getElementById('mainProductImage');
    const productInfo = document.getElementById('productDetailInfo');
    const defaultImage = productInfo?.dataset.defaultImage ?? '';
    const variationImages = document.getElementById('detailVariationImages');
    const variationRows = document.querySelectorAll('#detailVariations [data-variation-id]');
    const variationCartButton = document.getElementById('detailVariationAddToCart');
    const variationQty = document.getElementById('detailVariationQty');
    // Zajednička količina pored dugmeta — veže se na formu odabrane varijacije.
    const linkVariationQty = (formId, max) => {
        if (!variationQty) return;
        if (formId) variationQty.setAttribute('form', formId);
        else variationQty.removeAttribute('form');
        variationQty.max = String(max > 0 ? max : 99);
        variationQty.value = '1';
        variationQty.dispatchEvent(new Event('change'));
    };
    if (variationCartButton) {
        variationCartButton.hidden = false;
        variationRows.forEach((row) => {
            row.hidden = !row.contains(variationCartButton.form);
        });
    }
    const thumbnails = document.querySelectorAll('.product-thumbnail');
    const originalSrcset = mainImage?.getAttribute('srcset');
    const originalSrc = mainImage?.getAttribute('src');
    let selectedVariation = null;

    if (variationImages) {
        const title = document.getElementById('detailProductTitle');
        const breadcrumb = document.getElementById('detailProductBreadcrumb');
        const gallerySale = document.getElementById('detailGallerySale');
        const galleryPack = document.getElementById('detailGalleryPack');
        const price = document.getElementById('detailPrice');
        const sku = document.getElementById('detailProductSku');
        const stock = document.getElementById('detailProductStock');
        const purchaseOptions = document.getElementById('detailVariations')?.closest('.product-detail-variations-block');
        const options = Array.from(variationImages.querySelectorAll('button[data-variation-id]'));
        const priceBox = price.closest('.pd-options-price');
        const primaryForm = variationCartButton?.hasAttribute('data-primary-variation-form') && variationCartButton.form;
        const primaryDetails = {
            title: title.textContent,
            imageAlt: mainImage?.getAttribute('alt'),
            gallerySale: gallerySale.cloneNode(true),
            galleryPack: galleryPack.cloneNode(true),
            sku: sku.textContent,
            price: price.cloneNode(true),
            stock: stock.cloneNode(true),
            sale: priceBox.classList.contains('pd-options-price--sale'),
        };
        const resetVariation = () => {
            if (!selectedVariation) return;
            selectedVariation.setAttribute('aria-pressed', 'false');
            selectedVariation = null;
            title.textContent = primaryDetails.title;
            if (breadcrumb) breadcrumb.textContent = primaryDetails.title;
            gallerySale.replaceChildren(...primaryDetails.gallerySale.cloneNode(true).childNodes);
            galleryPack.replaceChildren(...primaryDetails.galleryPack.cloneNode(true).childNodes);
            sku.textContent = primaryDetails.sku;
            price.replaceChildren(...primaryDetails.price.cloneNode(true).childNodes);
            stock.replaceChildren(...primaryDetails.stock.cloneNode(true).childNodes);
            stock.className = primaryDetails.stock.className;
            priceBox.classList.toggle('pd-options-price--sale', primaryDetails.sale);
            variationRows.forEach((row) => { row.hidden = true; });
            if (variationCartButton) {
                if (primaryForm) variationCartButton.setAttribute('form', primaryForm.id);
                else variationCartButton.removeAttribute('form');
                linkVariationQty(primaryForm ? primaryForm.id : '', Number.parseInt(variationQty?.dataset.primaryMax, 10) || 99);
                variationCartButton.disabled = !primaryForm || variationCartButton.getAttribute('aria-busy') === 'true';
            }
            if (purchaseOptions) purchaseOptions.hidden = false;
            if (mainImage?.tagName === 'IMG') {
                if (originalSrcset) mainImage.srcset = originalSrcset;
                else mainImage.removeAttribute('srcset');
                mainImage.src = originalSrc;
                mainImage.dataset.fullSrc = defaultImage;
                mainImage.alt = primaryDetails.imageAlt || primaryDetails.title;
                const primaryThumbnail = document.querySelector('.pd-mobile-primary');
                primaryThumbnail?.classList.add('active');
                primaryThumbnail?.setAttribute('aria-pressed', 'true');
            }
        };
        document.querySelector('.pd-mobile-primary')?.addEventListener('click', resetVariation);
        variationImages.addEventListener('click', (event) => {
            const option = event.target.closest('button[data-variation-id]');
            if (!option) return;
            if (selectedVariation === option) {
                resetVariation();
                return;
            }

            selectedVariation = option;
            const { variationId, name, image, sale, inStock } = option.dataset;
            title.textContent = name;
            if (breadcrumb) breadcrumb.textContent = name;
            gallerySale.replaceChildren(option.querySelector('[data-variation-gallery-sale]').content.cloneNode(true));
            galleryPack.replaceChildren(option.querySelector('[data-variation-gallery-pack]').content.cloneNode(true));
            sku.textContent = option.dataset.sku;
            price.replaceChildren(option.querySelector('[data-variation-price]').content.cloneNode(true));
            priceBox.classList.toggle('pd-options-price--sale', sale === '1');
            stock.replaceChildren(option.querySelector('[data-variation-stock]').content.cloneNode(true));
            stock.classList.toggle('pd-price-stock--out', inStock !== '1');
            options.forEach((button) => button.setAttribute('aria-pressed', String(button === option)));
            variationRows.forEach((row) => {
                row.hidden = row.dataset.variationId !== variationId;
            });
            if (variationCartButton && inStock === '1') {
                variationCartButton.setAttribute('form', `detailVariationForm-${variationId}`);
                linkVariationQty(`detailVariationForm-${variationId}`, Number.parseInt(option.dataset.stock, 10) || 99);
                variationCartButton.disabled = variationCartButton.getAttribute('aria-busy') === 'true';
            }
            if (purchaseOptions) purchaseOptions.hidden = inStock !== '1';
            if (mainImage?.tagName === 'IMG') {
                if (!image && originalSrcset) {
                    mainImage.srcset = originalSrcset;
                } else {
                    mainImage.removeAttribute('srcset');
                }
                mainImage.src = image || originalSrc;
                mainImage.dataset.fullSrc = image || defaultImage;
                mainImage.alt = name;
                thumbnails.forEach((thumb) => {
                    thumb.classList.remove('active');
                    thumb.setAttribute('aria-pressed', 'false');
                });
            }
        });
    }

    thumbnails.forEach((thumb) => {
        thumb.addEventListener('click', () => {
            if (!mainImage || mainImage.tagName !== 'IMG') return;
            const src = thumb.dataset.src;
            if (src) {
                mainImage.src = src;
                if (thumb.dataset.srcset) {
                    mainImage.srcset = thumb.dataset.srcset;
                } else {
                    mainImage.removeAttribute('srcset');
                }
                if (thumb.dataset.full) {
                    mainImage.dataset.fullSrc = thumb.dataset.full;
                }
                if (thumb.dataset.width) mainImage.width = thumb.dataset.width;
                if (thumb.dataset.height) mainImage.height = thumb.dataset.height;
                thumbnails.forEach((t) => {
                    t.classList.remove('active');
                    t.setAttribute('aria-pressed', 'false');
                });
                thumb.classList.add('active');
                thumb.setAttribute('aria-pressed', 'true');
            }
        });
    });

    const gallery = document.getElementById('mainProductImageWrap');
    thumbnails.forEach((thumb) => {
        thumb.setAttribute('aria-pressed', String(thumb.classList.contains('active')));
    });
    if (gallery && mainImage?.tagName === 'IMG' && thumbnails.length > 1) {
        let start = null;
        const moveImage = (direction) => {
            const current = Array.from(thumbnails).findIndex(t => t.classList.contains('active'));
            thumbnails[(Math.max(0, current) + direction + thumbnails.length) % thumbnails.length].click();
        };
        gallery.tabIndex = 0;
        gallery.setAttribute('role', 'region');
        gallery.setAttribute('aria-label', 'Galerija proizvoda — prevucite lijevo ili desno za promjenu slike');
        mainImage.draggable = false;
        gallery.addEventListener('pointerdown', event => {
            if (!event.isPrimary || event.button !== 0 || event.target.closest('button, a')) return;
            start = { x: event.clientX, y: event.clientY, id: event.pointerId };
            gallery.setPointerCapture(event.pointerId);
        });
        gallery.addEventListener('pointerup', event => {
            if (!start || start.id !== event.pointerId) return;
            const dx = event.clientX - start.x;
            const dy = event.clientY - start.y;
            start = null;
            if (Math.abs(dx) >= 40 && Math.abs(dx) > Math.abs(dy) * 1.3) {
                moveImage(dx < 0 ? 1 : -1);
            }
        });
        gallery.addEventListener('pointercancel', () => { start = null; });
        gallery.addEventListener('lostpointercapture', () => { start = null; });
        gallery.addEventListener('keydown', event => {
            if (event.target !== gallery) return;
            if (event.key === 'ArrowRight' || event.key === 'ArrowLeft') {
                event.preventDefault();
                moveImage(event.key === 'ArrowRight' ? 1 : -1);
            }
        });
    }

    function getCsrfToken() {
        const meta = document.querySelector('meta[name="csrf-token"]');
        if (meta && meta.content) return meta.content;
        const input = document.querySelector('input[name="csrfmiddlewaretoken"]');
        if (input && input.value) return input.value;
        const match = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
        return match ? decodeURIComponent(match[1]) : '';
    }

    function triggerCartAddPulse(cartBtn) {
        cartBtn.classList.remove('cart-btn--pulse-once');
        void cartBtn.offsetWidth;
        cartBtn.classList.add('cart-btn--pulse-once');
        const svg = cartBtn.querySelector('.cart-btn-svg');
        if (!svg) {
            cartBtn.classList.remove('cart-btn--pulse-once');
            return;
        }
        const clearPulse = (event) => {
            if (event.animationName !== 'cart-icon-add-pulse') return;
            cartBtn.classList.remove('cart-btn--pulse-once');
            svg.removeEventListener('animationend', clearPulse);
        };
        svg.addEventListener('animationend', clearPulse);
    }

    function updateCartBadge(count) {
        const cartBtn = document.querySelector('.cart-btn');
        if (!cartBtn) return;
        const previousCount = parseInt(cartBtn.dataset.cartCount || '0', 10);
        const nextCount = Math.max(0, parseInt(count, 10) || 0);
        let badge = cartBtn.querySelector('.cart-badge');
        if (!badge) {
            badge = document.createElement('span');
            badge.className = 'cart-badge';
            const icon = cartBtn.querySelector('.nav-action-icon');
            (icon || cartBtn).appendChild(badge);
        }
        badge.textContent = String(nextCount);
        if (nextCount > 0) {
            cartBtn.classList.add('cart-btn--has-items');
            if (nextCount > previousCount) {
                triggerCartAddPulse(cartBtn);
            }
        } else {
            cartBtn.classList.remove('cart-btn--has-items', 'cart-btn--pulse-once');
        }
        cartBtn.dataset.cartCount = String(nextCount);
    }

    function showCartToast(message) {
        if (typeof window.showCartToast === 'function' && window.showCartToast !== showCartToast) {
            window.showCartToast(message);
            return;
        }
        const text = String(message || '').trim();
        if (!text) return;
        const isError = /nije uspjelo|rasprodan|odaberite|nije dostup|greška|na stanju|smanjena na dostupno/i.test(text);
        if (!isError) return;
        let toast = document.querySelector('.cart-toast');
        if (!toast) {
            toast = document.createElement('p');
            toast.className = 'cart-toast';
            document.body.appendChild(toast);
        }
        toast.textContent = text;
        toast.classList.add('cart-toast--visible');
        clearTimeout(showCartToast.timer);
        showCartToast.timer = setTimeout(() => {
            toast.classList.remove('cart-toast--visible');
        }, 2200);
    }

    const gratisOverlay = document.getElementById('gratisOfferOverlay');
    const gratisImage = document.getElementById('gratisOfferImage');
    const gratisTitle = document.getElementById('gratisOfferTitle');
    const gratisText = document.getElementById('gratisOfferText');
    const gratisHeadline = document.getElementById('gratisOfferHeadline');
    const gratisLabel = document.getElementById('gratisOfferLabel');
    const gratisBadge = document.getElementById('gratisOfferBadge');
    const gratisPrices = document.getElementById('gratisOfferPrices');
    const gratisOriginal = document.getElementById('gratisOfferOriginal');
    const gratisDiscounted = document.getElementById('gratisOfferDiscounted');
    const gratisAccept = document.getElementById('gratisOfferAccept');
    const gratisDecline = document.getElementById('gratisOfferDecline');
    const gratisClose = document.getElementById('gratisOfferClose');
    const gratisQtyInput = document.getElementById('gratisOfferQty');
    const gratisQtyMinus = document.getElementById('gratisOfferQtyMinus');
    const gratisQtyPlus = document.getElementById('gratisOfferQtyPlus');

    let pendingGratisForm = null;
    let pendingGratisOffer = null;

    function getGratisOfferQty() {
        if (!gratisQtyInput) return 1;
        let n = parseInt(gratisQtyInput.value, 10);
        if (!Number.isFinite(n) || n < 1) n = 1;
        if (n > 99) n = 99;
        return n;
    }

    function setGratisOfferQty(value) {
        if (!gratisQtyInput) return;
        let n = parseInt(value, 10);
        if (!Number.isFinite(n) || n < 1) n = 1;
        if (n > 99) n = 99;
        gratisQtyInput.value = String(n);
        if (gratisQtyMinus) gratisQtyMinus.disabled = n <= 1;
        if (gratisQtyPlus) gratisQtyPlus.disabled = n >= 99;
    }

    function syncGratisQtyButtons() {
        setGratisOfferQty(getGratisOfferQty());
    }

    function closeGratisOfferModal() {
        if (!gratisOverlay) return;
        gratisOverlay.classList.remove('is-visible');
        gratisOverlay.hidden = true;
        document.body.classList.remove('popup-open');
        pendingGratisForm = null;
        pendingGratisOffer = null;
    }

    function fillGratisOfferModal(offer) {
        if (gratisLabel) {
            gratisLabel.textContent = offer.label || 'Dobra kupovina';
        }
        if (gratisTitle) gratisTitle.textContent = offer.gratis_naziv || '';
        if (gratisHeadline) {
            gratisHeadline.textContent = offer.headline || '';
            gratisHeadline.hidden = !offer.headline;
        }
        if (gratisText) {
            if (offer.has_discount) {
                const pctHtml = offer.is_full_discount
                    ? '<strong class="gratis-offer-pct">GRATIS</strong>'
                    : `<strong class="gratis-offer-pct">−${offer.pct}%</strong>`;
                gratisText.innerHTML =
                    `Želite li uz ovaj artikal i ovo sa <strong>AKCIJSKOM</strong> cijenom ${pctHtml}?`;
            } else {
                gratisText.innerHTML = 'Želite li uz ovaj artikal i ovo?';
            }
        }

        if (gratisImage) {
            if (offer.slika_url) {
                gratisImage.src = offer.slika_url;
                gratisImage.alt = offer.gratis_naziv || '';
                gratisImage.hidden = false;
            } else {
                gratisImage.removeAttribute('src');
                gratisImage.alt = '';
                gratisImage.hidden = true;
            }
        }

        if (gratisPrices && gratisOriginal && gratisDiscounted) {
            if (offer.has_discount) {
                gratisOriginal.textContent = `${offer.original_price} KM`;
                gratisOriginal.hidden = false;
                gratisDiscounted.textContent = `${offer.discounted_price} KM`;
            } else {
                gratisOriginal.textContent = '';
                gratisOriginal.hidden = true;
                gratisDiscounted.textContent =
                    `${offer.discounted_price || offer.original_price} KM`;
            }
            gratisPrices.hidden = false;
        }
        if (gratisBadge) {
            if (offer.badge) {
                gratisBadge.textContent = offer.badge;
                gratisBadge.hidden = false;
            } else {
                gratisBadge.textContent = '';
                gratisBadge.hidden = true;
            }
        }
        setGratisOfferQty(1);
        if (gratisAccept) gratisAccept.textContent = 'DA — dodaj i ovo';
        if (gratisDecline) gratisDecline.textContent = 'NE — samo ovaj artikal';
    }

    function openGratisOfferModal(offer, form) {
        if (!gratisOverlay || !offer || !form) return;

        pendingGratisForm = form;
        pendingGratisOffer = offer;
        fillGratisOfferModal(offer);

        gratisOverlay.hidden = false;
        requestAnimationFrame(() => {
            gratisOverlay.classList.add('is-visible');
        });
        document.body.classList.add('popup-open');
    }

    async function submitGratisChoice(choice) {
        if (!pendingGratisForm || !pendingGratisOffer) return;
        const form = pendingGratisForm;
        const offer = pendingGratisOffer;
        const offerQty = getGratisOfferQty();
        closeGratisOfferModal();
        await submitAddToCartForm(form, {
            gratis_choice: choice,
            gratis_akcija_id: String(offer.akcija_id),
            gratis_quantity: String(choice === 'yes' ? offerQty : 1),
        });
    }

    /* —— Kupi više (količinski %) — modal nakon Dodaj u korpu —— */
    const qtyDealOverlay = document.getElementById('qtyDealOfferOverlay');
    const qtyDealClose = document.getElementById('qtyDealOfferClose');
    const qtyDealDecline = document.getElementById('qtyDealOfferDecline');
    const qtyDealTitle = document.getElementById('qtyDealOfferTitle');
    const qtyDealKicker = document.getElementById('qtyDealOfferKicker');
    const qtyDealMessage = document.getElementById('qtyDealOfferMessage');
    const qtyDealSave = document.getElementById('qtyDealOfferSave');
    const qtyDealBase = document.getElementById('qtyDealOfferBase');
    const qtyDealImage = document.getElementById('qtyDealOfferImage');
    const qtyDealTiers = document.getElementById('qtyDealOfferTiers');
    let pendingQtyDealForm = null;
    let pendingQtyDealOffer = null;

    function closeQtyDealOfferModal() {
        if (!qtyDealOverlay) return;
        qtyDealOverlay.classList.remove('is-visible');
        qtyDealOverlay.hidden = true;
        document.body.classList.remove('popup-open');
        pendingQtyDealForm = null;
        pendingQtyDealOffer = null;
        if (qtyDealTiers) qtyDealTiers.innerHTML = '';
    }

    function openQtyDealOfferModal(offer, form) {
        if (!qtyDealOverlay || !offer || !form) return;
        pendingQtyDealForm = form;
        pendingQtyDealOffer = offer;

        if (qtyDealKicker) qtyDealKicker.textContent = offer.headline || 'Kupi više — veći popust';
        if (qtyDealTitle) qtyDealTitle.textContent = offer.product_name || '';
        if (qtyDealMessage) {
            qtyDealMessage.textContent = offer.message
                || 'Uzmi veću količinu i uštedi. Ili nastavi s onim što si već izabrao.';
        }
        if (qtyDealBase) {
            qtyDealBase.textContent = offer.base_price
                ? `Regularna cijena: ${offer.base_price} KM / kom`
                : '';
        }
        if (qtyDealSave) {
            if (offer.best_usteda) {
                qtyDealSave.hidden = false;
                qtyDealSave.textContent = `Uštedi do ${offer.best_usteda} KM`;
            } else {
                qtyDealSave.hidden = true;
                qtyDealSave.textContent = '';
            }
        }
        if (qtyDealImage) {
            if (offer.image_url) {
                qtyDealImage.src = offer.image_url;
                qtyDealImage.alt = offer.product_name || '';
                qtyDealImage.hidden = false;
            } else {
                qtyDealImage.removeAttribute('src');
                qtyDealImage.hidden = true;
            }
        }
        if (qtyDealDecline) {
            qtyDealDecline.textContent = offer.decline_label
                || 'Ne, hvala — dodaj samo moju količinu';
        }
        if (qtyDealTiers) {
            const options = offer.options || [];
            qtyDealTiers.innerHTML = options.map((opt) => {
                const bestClass = opt.is_best ? ' is-best' : '';
                const bestTag = opt.is_best
                    ? '<span class="qty-deal-offer-tier-best-tag">Najbolja ušteda</span>'
                    : '';
                return (
                    `<button type="button" class="qty-deal-offer-tier${bestClass}" ` +
                    `data-tier-id="${opt.id}" data-quantity="${opt.quantity}">` +
                    bestTag +
                    `<span class="qty-deal-offer-tier-top">` +
                    `<span class="qty-deal-offer-tier-qty">×${opt.quantity}</span>` +
                    `<span class="qty-deal-offer-tier-badge">-${opt.pct_label}%</span>` +
                    `</span>` +
                    `<span class="qty-deal-offer-tier-price">` +
                    `<span class="qty-deal-offer-tier-was">${opt.line_bazna} KM</span>` +
                    `<span class="qty-deal-offer-tier-now">${opt.line_snizena} KM</span>` +
                    `</span>` +
                    `<span class="qty-deal-offer-tier-meta">` +
                    `Ušteda ${opt.usteda} KM · ${opt.unit_snizena} KM / kom` +
                    `</span></button>`
                );
            }).join('');
            qtyDealTiers.querySelectorAll('.qty-deal-offer-tier').forEach((btn) => {
                btn.addEventListener('click', () => {
                    const tierId = btn.getAttribute('data-tier-id') || '';
                    const qty = btn.getAttribute('data-quantity') || '2';
                    submitQtyDealTier(tierId, qty);
                });
            });
        }

        qtyDealOverlay.hidden = false;
        requestAnimationFrame(() => {
            qtyDealOverlay.classList.add('is-visible');
        });
        document.body.classList.add('popup-open');
    }

    async function submitQtyDealTier(tierId, quantity) {
        if (!pendingQtyDealForm || !pendingQtyDealOffer) return;
        const form = pendingQtyDealForm;
        const offer = pendingQtyDealOffer;
        closeQtyDealOfferModal();
        await submitAddToCartForm(form, {
            akcija_id: String(offer.akcija_id),
            tier_id: String(tierId),
            quantity: String(quantity),
        });
    }

    async function submitQtyDealDecline() {
        if (!pendingQtyDealForm) return;
        const form = pendingQtyDealForm;
        closeQtyDealOfferModal();
        // Odbijeno: dodaj originalnu količinu koju je kupac unio (bez tier popusta)
        await submitAddToCartForm(form, {
            qty_deal_choice: 'no',
        });
    }

    if (qtyDealDecline && !qtyDealDecline.dataset.qtyDealBound) {
        qtyDealDecline.dataset.qtyDealBound = '1';
        qtyDealDecline.addEventListener('click', () => submitQtyDealDecline());
    }
    if (qtyDealClose && !qtyDealClose.dataset.qtyDealBound) {
        qtyDealClose.dataset.qtyDealBound = '1';
        qtyDealClose.addEventListener('click', () => submitQtyDealDecline());
    }

    // Samo jedan handler za količinu (+1 / −1) — ne dijeli sa main.js / generic qty
    if (gratisQtyMinus && !gratisQtyMinus.dataset.ponudaBound) {
        gratisQtyMinus.dataset.ponudaBound = '1';
        gratisQtyMinus.addEventListener('click', (e) => {
            e.preventDefault();
            e.stopPropagation();
            setGratisOfferQty(getGratisOfferQty() - 1);
        });
    }
    if (gratisQtyPlus && !gratisQtyPlus.dataset.ponudaBound) {
        gratisQtyPlus.dataset.ponudaBound = '1';
        gratisQtyPlus.addEventListener('click', (e) => {
            e.preventDefault();
            e.stopPropagation();
            setGratisOfferQty(getGratisOfferQty() + 1);
        });
    }
    if (gratisQtyInput && !gratisQtyInput.dataset.ponudaBound) {
        gratisQtyInput.dataset.ponudaBound = '1';
        gratisQtyInput.addEventListener('change', syncGratisQtyButtons);
        gratisQtyInput.addEventListener('input', syncGratisQtyButtons);
    }

    if (gratisAccept && !gratisAccept.dataset.ponudaBound) {
        gratisAccept.dataset.ponudaBound = '1';
        gratisAccept.addEventListener('click', () => submitGratisChoice('yes'));
    }
    if (gratisDecline && !gratisDecline.dataset.ponudaBound) {
        gratisDecline.dataset.ponudaBound = '1';
        gratisDecline.addEventListener('click', () => submitGratisChoice('no'));
    }
    // X = isto kao NE: zatvori i dodaj samo trigger artikal u korpu
    if (gratisClose && !gratisClose.dataset.ponudaBound) {
        gratisClose.dataset.ponudaBound = '1';
        gratisClose.addEventListener('click', () => submitGratisChoice('no'));
    }

    async function submitAddToCartForm(form, extraFields = {}) {
        const submitButtons = Array.from(form.elements).filter(control => control.type === 'submit');
        const body = new URLSearchParams(new FormData(form));
        body.set('stay', '1');
        Object.entries(extraFields).forEach(([key, value]) => {
            body.set(key, value);
        });

        submitButtons.forEach(button => { button.disabled = true; });
        if (submitButtons.includes(variationCartButton)) variationCartButton.setAttribute('aria-busy', 'true');
        try {
            const response = await fetch(form.action, {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/x-www-form-urlencoded',
                    'X-CSRFToken': getCsrfToken(),
                    'X-Requested-With': 'XMLHttpRequest',
                },
                body: body.toString(),
            });
            const data = await response.json();
            if (!response.ok || !data.ok) {
                throw new Error(data.message || 'Dodavanje u korpu nije uspjelo.');
            }
            if (data.requires_bundle_confirm) {
                const n = parseInt(data.available_sets, 10) || 0;
                const ok = window.confirm(data.message || 'Nema dovoljno setova na stanju.');
                if (ok && n > 0) {
                    await submitAddToCartForm(form, {
                        bundle_confirm: '1',
                        quantity: String(n),
                    });
                }
                return;
            }
            if (data.requires_qty_deal_choice && data.qty_deal_offer) {
                // Još NIJE u korpi — izaberi količinski tier ili odbij (onda se doda originalna količina)
                if (typeof window.closeProductOtherOptionsModal === 'function') {
                    window.closeProductOtherOptionsModal();
                }
                openQtyDealOfferModal(data.qty_deal_offer, form);
                return;
            }
            if (data.requires_gratis_choice && data.gratis_offer) {
                // Još NIJE u korpi — čekaj DA/NE (svaki put dok je ponuda aktivna)
                if (typeof window.closeProductOtherOptionsModal === 'function') {
                    window.closeProductOtherOptionsModal();
                }
                openGratisOfferModal(data.gratis_offer, form);
                return;
            }
            updateCartBadge(data.cart_count);
            if (form.dataset.buyNowTarget) {
                const target = new URL(form.dataset.buyNowTarget, location.origin);
                if (target.origin === location.origin) { window.location.assign(target.href); return; }
            }
            showCartToast(data.message);
            if (data.upsell_html && typeof window.handleUpsellResponse === 'function') {
                window.handleUpsellResponse(data.upsell_html);
            }
            if (data.meta_add_to_cart && typeof window.trackMetaAddToCart === 'function') {
                window.trackMetaAddToCart(data.meta_add_to_cart);
            }
        } catch (err) {
            showCartToast(err.message || 'Dodavanje u korpu nije uspjelo.');
        } finally {
            submitButtons.forEach((button) => {
                button.disabled = button === variationCartButton && !button.form;
            });
            if (submitButtons.includes(variationCartButton)) variationCartButton.removeAttribute('aria-busy');
        }
    }

    // Show the available stock in quantity validation messages.
    document.querySelectorAll('#productQuantityInput, .product-qty-input').forEach(input => {
        const updateQuantityValidity = () => {
            input.setCustomValidity('');
            if (input.validity.rangeOverflow) {
                input.setCustomValidity(`Dostupna količina za narudžbu: ${input.max} kom.`);
            }
        };
        input.addEventListener('input', updateQuantityValidity);
        input.addEventListener('change', updateQuantityValidity);
        input.addEventListener('invalid', updateQuantityValidity);
    });

    function chooseProductQuantity(form) {
        const dialog = document.getElementById('productQuantityDialog');
        const input = document.getElementById('productQuantityInput');
        const quantity = form.querySelector('[name="quantity"]');
        if (!dialog || !input || !quantity || dialog.open) return Promise.resolve(false);
        const maximum = Number(quantity.dataset.quantityMax);
        if (maximum > 0) input.max = String(maximum);
        else input.removeAttribute('max');
        input.setCustomValidity('');
        input.value = quantity.value || '1';
        dialog.returnValue = '';
        return new Promise(resolve => {
            dialog.addEventListener('close', () => {
                const confirmed = dialog.returnValue === 'confirm';
                if (confirmed) quantity.value = input.value;
                resolve(confirmed);
            }, { once: true });
            dialog.querySelector('[data-quantity-cancel]').onclick = () => dialog.close('cancel');
            dialog.showModal();
            input.focus();
            input.select();
        });
    }

    document.querySelectorAll('form.add-to-cart-form, form.product-detail-variation-form, form.product-other-options-form, form.pd-bundle__form, form.pd-flash__form, form.pd-qtydeal__form').forEach((form) => {
        form.addEventListener('submit', async (event) => {
            event.preventDefault();
            form.dataset.buyNowTarget = event.submitter?.dataset.buyNow || '';
            // Glavno dugme dodaje odmah (količina 1), bez dijaloga za izbor količine.
            submitAddToCartForm(form);
        });
    });

    (function initOtherOptionsModal() {
        const modal = document.getElementById('productOtherOptionsModal');
        const openBtn = document.getElementById('productOtherOptionsBtn');
        if (!modal || !openBtn) return;

        const close = () => {
            modal.hidden = true;
            modal.setAttribute('aria-hidden', 'true');
            document.body.classList.remove('product-other-options-open');
        };
        const open = () => {
            modal.hidden = false;
            modal.setAttribute('aria-hidden', 'false');
            document.body.classList.add('product-other-options-open');
        };

        openBtn.addEventListener('click', open);
        modal.querySelectorAll('[data-other-options-close]').forEach((el) => {
            el.addEventListener('click', close);
        });
        document.addEventListener('keydown', (event) => {
            if (event.key === 'Escape' && !modal.hidden) {
                close();
            }
        });
        window.closeProductOtherOptionsModal = close;
    })();

    document.querySelectorAll('.product-qty-selector').forEach((selector) => {
        // + Ponuda modal ima vlastiti +1 handler — ne dodavaj drugi
        if (selector.hasAttribute('data-ponuda-qty') || selector.closest('#gratisOfferOverlay')) {
            return;
        }
        const input = selector.querySelector('.product-qty-input');
        const minusBtn = selector.querySelector('.product-qty-btn--minus');
        const plusBtn = selector.querySelector('.product-qty-btn--plus');
        if (!input || !minusBtn || !plusBtn) return;
        if (input.id === 'gratisOfferQty') return;

        const min = Number.parseInt(input.min, 10) || 1;
        // Max se čita svaki put — varijacija ga mijenja pri odabiru.
        const maxOf = () => Number.parseInt(input.max, 10) || 99;

        const syncButtons = () => {
            const value = Number.parseInt(input.value, 10) || min;
            minusBtn.disabled = value <= min;
            plusBtn.disabled = value >= maxOf();
        };

        minusBtn.addEventListener('click', () => {
            const value = Number.parseInt(input.value, 10) || min;
            if (value > min) {
                input.value = String(value - 1);
                syncButtons();
            }
        });

        plusBtn.addEventListener('click', () => {
            const value = Number.parseInt(input.value, 10) || min;
            if (value < maxOf()) {
                input.value = String(value + 1);
                syncButtons();
            }
        });

        input.addEventListener('change', () => {
            let value = Number.parseInt(input.value, 10);
            if (!Number.isFinite(value) || value < min) value = min;
            if (value > maxOf()) value = maxOf();
            input.value = String(value);
            syncButtons();
        });

        syncButtons();
    });

    (function initAkcijskaPonuda() {
        document.querySelectorAll('.pd-flash').forEach((root) => {
            const expires = parseInt(root.getAttribute('data-flash-expires') || '0', 10) || 0;
            const hEl = root.querySelector('[data-flash-h]');
            const mEl = root.querySelector('[data-flash-m]');
            const sEl = root.querySelector('[data-flash-s]');
            function pad(n) {
                return String(Math.max(0, n)).padStart(2, '0');
            }
            function tick() {
                if (!expires || !hEl || !mEl || !sEl) return;
                let left = Math.floor(expires - Date.now() / 1000);
                if (left < 0) left = 0;
                const h = Math.floor(left / 3600);
                const m = Math.floor((left % 3600) / 60);
                const s = left % 60;
                hEl.textContent = pad(h);
                mEl.textContent = pad(m);
                sEl.textContent = pad(s);
            }
            if (hEl && mEl && sEl) {
                tick();
                if (expires) setInterval(tick, 1000);
            }

            const track = root.querySelector('[data-flash-track]');
            const prev = root.querySelector('[data-flash-prev]');
            const next = root.querySelector('[data-flash-next]');
            function scrollByCard(dir) {
                if (!track) return;
                const card = track.querySelector('.pd-flash__card');
                const w = card ? card.getBoundingClientRect().width + 12 : 240;
                track.scrollBy({ left: dir * w, behavior: 'smooth' });
            }
            prev?.addEventListener('click', () => scrollByCard(-1));
            next?.addEventListener('click', () => scrollByCard(1));
        });
    })();

});
