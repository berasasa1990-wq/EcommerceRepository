from decimal import ROUND_HALF_UP, Decimal

from django.db.models import Prefetch

from .models import Akcija, AkcijaFlashLine, Product, ProductVariation, _price_with_stock_sale
from .upsell import get_deal_info_for_cart_item, get_quantity_deal, calculate_deal_adjusted_total

PDV_STOPA = Decimal('0.17')


def stock_on_hand(product=None, variation=None):
    """Količina na stanju za SKU (varijacija ima prednost)."""
    if product is None and variation is not None:
        product = variation.artikal
    if product is None:
        return 0
    from .storefront_stock import sku_quantity
    return sku_quantity(product, variation)


def stock_limit_message(on_hand):
    if on_hand <= 0:
        return 'Artikal je rasprodan.'
    if on_hand == 1:
        return 'Na stanju je samo 1 kom.'
    return f'Na stanju je samo {on_hand} kom.'


def izracunaj_pdv(ukupno_sa_pdvom):
    ukupno_sa_pdvom = Decimal(ukupno_sa_pdvom)
    bez_pdv = (ukupno_sa_pdvom / (Decimal('1') + PDV_STOPA)).quantize(
        Decimal('0.01'), rounding=ROUND_HALF_UP,
    )
    pdv = (ukupno_sa_pdvom - bez_pdv).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    return {
        'bez_pdv': bez_pdv,
        'pdv': pdv,
        'sa_pdvom': ukupno_sa_pdvom.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP),
    }


class Cart:
    VIBER_COUPON_CLAIMS_KEY = 'viber_coupon_claims'
    SESSION_KEY = 'cart'
    COUPON_KEY = 'applied_coupon'
    COUPON_APPLIED_KEY = 'coupon_applied_by_user'
    COUPON_KEEP_KEY = 'coupon_keep_after_apply'
    RECOVERY_DISCOUNT_KEY = 'cart_recovery_discount_percent'
    FREE_SHIPPING_KEY = 'cart_free_shipping_first'

    def __init__(self, request):
        self.request = request
        cart = request.session.get(self.SESSION_KEY)
        if not isinstance(cart, dict):
            cart = {}
        self.cart = cart

    def save(self):
        self.request.session[self.SESSION_KEY] = self.cart
        self.request.session.modified = True

    def _line_key(self, product_id, variation_id=None, *, promo=False):
        """
        Promo/ponuda i redovna cijena su odvojene stavke.
        Prihvaćena ponuda ostaje sniženom cijenom; ručno dodavanje istog artikla = regularna cijena.
        """
        base = f'{product_id}:{variation_id or 0}'
        return f'{base}:promo' if promo else base

    def add(
        self,
        product,
        variation=None,
        quantity=1,
        custom_price=None,
        *,
        promo_bazna=None,
        gratis_akcija_id=None,
        discount_source=None,
        discount_percent=None,
    ):
        is_promo = custom_price is not None
        key = self._line_key(
            product.pk,
            variation.pk if variation else None,
            promo=is_promo,
        )
        quantity = max(1, int(quantity or 1))
        remaining = self.remaining_stock(product, variation)
        if remaining <= 0:
            return 0
        quantity = min(quantity, remaining)
        sku = variation or product
        if variation is not None:
            variation.artikal = product
        stock_sale = product.current_stock_sale_percent(variation, in_stock=True)
        prikazna = _price_with_stock_sale(sku.price_before_stock_sale, sku.bazna_cijena, stock_sale)
        if custom_price is not None:
            price = Decimal(str(custom_price))
            bazna = Decimal(str(promo_bazna)) if promo_bazna is not None else prikazna
            na_akciji = price < bazna
        else:
            price = prikazna
            bazna = sku.bazna_cijena
            na_akciji = price < bazna
        # Izvor popusta (za email / evidenciju)
        source = (discount_source or '').strip()
        pct = discount_percent
        if pct is None and is_promo and bazna and bazna > 0 and price < bazna:
            try:
                pct = ((bazna - price) / bazna * Decimal('100')).quantize(Decimal('0.01'))
            except Exception:
                pct = None
        if not source and is_promo:
            if gratis_akcija_id is not None:
                source = f'Gratis / bundle akcija #{gratis_akcija_id}'
            elif price == 0:
                source = 'Online nagrada / gratis artikal'
            else:
                source = 'Specijalna ponuda'
        if not source and na_akciji and price < bazna:
            source = 'Katalog akcija (snižena cijena)'

        varijacija_naziv = variation.naziv if variation else ''
        naziv = product.naziv
        sifra = (variation.prikazna_sifra if variation else None) or product.sifra or ''
        slika = ''
        if variation and variation.slika:
            slika = variation.slika.url
        elif product.prikazna_slika:
            slika = product.prikazna_slika.url

        if key in self.cart:
            # Ista vrsta stavke (promo ili regular) — samo količina
            self.cart[key]['quantity'] += quantity
            # Ne prepisuj promo cijenu redovnim dodavanjem (i obrnuto)
            if is_promo:
                self.cart[key]['cijena'] = str(price)
                self.cart[key]['bazna_cijena'] = str(bazna)
                self.cart[key]['na_akciji'] = na_akciji
                self.cart[key]['timer_akcija'] = True
                self.cart[key]['upsell'] = True
                self.cart[key]['promo_line'] = True
                if source:
                    self.cart[key]['discount_source'] = source
                if pct is not None:
                    self.cart[key]['discount_percent'] = str(pct)
            if gratis_akcija_id is not None:
                self.cart[key]['gratis_akcija_id'] = gratis_akcija_id
                self.cart[key]['gratis_promo'] = True
        else:
            self.cart[key] = {
                'product_id': product.pk,
                'slug': product.slug,
                'variation_id': variation.pk if variation else None,
                'naziv': naziv,
                'product_naziv': product.naziv,
                'varijacija_naziv': varijacija_naziv,
                'sifra': sifra,
                'cijena': str(price),
                'bazna_cijena': str(bazna),
                'na_akciji': na_akciji,
                'slika': slika,
                'quantity': quantity,
                'upsell': bool(is_promo),
                'timer_akcija': bool(is_promo),
                'promo_line': bool(is_promo),
            }
            if source:
                self.cart[key]['discount_source'] = source
            if pct is not None:
                self.cart[key]['discount_percent'] = str(pct)
            if gratis_akcija_id is not None:
                self.cart[key]['gratis_akcija_id'] = gratis_akcija_id
                self.cart[key]['gratis_promo'] = True
        if not is_promo and (stock_sale or product.has_running_home_offer()):
            self.cart[key]['home_offer_price'] = True
        self.save()
        self._track_line(key)
        return quantity

    def _stock_keys(self):
        from .storefront_stock import stock_item

        variants = ProductVariation.objects.select_related('artikal', 'source_product').in_bulk({
            item['variation_id'] for item in self.cart.values() if item.get('variation_id')
        })
        keys = {}
        for key, item in self.cart.items():
            variant = variants.get(item.get('variation_id'))
            if variant is None:
                keys[key] = (item['product_id'], item.get('variation_id') or None)
            else:
                product, variation = stock_item(variant.artikal, variant)
                keys[key] = (product.pk, variation.pk if variation else None)
        return keys

    def _quantity_for_stock_key(self, stock_key, keys, exclude_key=None):
        return sum(
            max(0, int(self.cart[key].get('quantity') or 0))
            for key, identity in keys.items() if key != exclude_key and identity == stock_key
        )

    def remaining_stock(self, product, variation=None, *, exclude_key=None):
        from .storefront_stock import sku_quantity, stock_item

        product, variation = stock_item(product, variation)
        on_hand = sku_quantity(product, variation)
        in_cart = self._quantity_for_stock_key(
            (product.pk, variation.pk if variation else None), self._stock_keys(), exclude_key,
        )
        return max(0, on_hand - in_cart)

    def availability(self, *, products=None, variants=None):
        """Fresh, batched SKU availability; warehouse-managed items use physical locations."""
        if products is None:
            products = Product.objects.in_bulk({item['product_id'] for item in self.cart.values()})
        if variants is None:
            variants = ProductVariation.objects.select_related('source_product').in_bulk({
                item['variation_id'] for item in self.cart.values() if item.get('variation_id')
            })
        from .storefront_stock import available_quantity, stock_item, warehouse_quantities
        targets = {}
        result = {}
        for key, item in self.cart.items():
            product = products.get(item['product_id'])
            variant_id = item.get('variation_id')
            variant = variants.get(variant_id) if variant_id else None
            if not product or not product.aktivan or product.sakriven_do_stanja or (variant_id and (not variant or variant.artikal_id != product.pk)):
                result[key] = 0
            else:
                targets[key] = stock_item(product, variant)
        tracked, quantities = warehouse_quantities({product.pk for product, _ in targets.values()})
        for key, (product, variant) in targets.items():
            result[key] = available_quantity(product, variant, tracked, quantities)
        return result

    def clamp_to_stock(self):
        """Smanji / ukloni stavke iznad stanja. Vraća (changed, poruke)."""
        changed = False
        notices = []
        available = self.availability()
        stock_keys = self._stock_keys()
        for key in list(self.cart.keys()):
            item = self.cart.get(key)
            if not item:
                continue
            on_hand = available.get(key, 0)
            if on_hand <= 0:
                continue  # Keep sold-out lines visible until the customer removes them.
            others = self._quantity_for_stock_key(stock_keys[key], stock_keys, key)
            max_qty = max(0, on_hand - others)
            qty = max(0, int(item.get('quantity') or 0))
            if max_qty <= 0:
                self.remove(key)
                del stock_keys[key]
                changed = True
                notices.append(stock_limit_message(on_hand))
            elif qty > max_qty:
                self.cart[key]['quantity'] = max_qty
                self.save()
                self._track_line(key)
                changed = True
                notices.append(stock_limit_message(on_hand))
        return changed, notices

    def remove(self, key):
        if key in self.cart:
            del self.cart[key]
            self.save()
            self._untrack_line(key)

    def set_quantity(self, key, quantity):
        if key not in self.cart:
            return 0
        if quantity <= 0:
            self.remove(key)
            return 0
        item = self.cart[key]
        product, variation = self.get_product_and_variation(item)
        if not product:
            self.remove(key)
            return 0
        max_qty = self.remaining_stock(product, variation, exclude_key=key)
        if max_qty <= 0:
            self.remove(key)
            return 0
        quantity = min(int(quantity), max_qty)
        self.cart[key]['quantity'] = quantity
        self.save()
        self._track_line(key)
        return quantity

    def clear(self):
        self._untrack_all()
        self.cart = {}
        self.clear_coupon()
        self.clear_recovery_discount()
        self.clear_free_shipping()
        try:
            from .online_gift import clear_session_reward
            clear_session_reward(self.request)
        except Exception:
            pass
        self.save()

    def get_recovery_discount_percent(self):
        raw = self.request.session.get(self.RECOVERY_DISCOUNT_KEY)
        if raw in (None, ''):
            return Decimal('0')
        try:
            percent = Decimal(str(raw))
        except Exception:
            return Decimal('0')
        if percent <= 0:
            return Decimal('0')
        return min(percent, Decimal('50'))

    def set_recovery_discount(self, percent):
        percent = Decimal(str(percent or 0))
        if percent <= 0:
            self.clear_recovery_discount()
            return
        self.request.session[self.RECOVERY_DISCOUNT_KEY] = str(
            min(percent, Decimal('50')).quantize(Decimal('0.01')),
        )
        self.request.session.modified = True

    def clear_recovery_discount(self):
        if self.RECOVERY_DISCOUNT_KEY in self.request.session:
            del self.request.session[self.RECOVERY_DISCOUNT_KEY]
            self.request.session.modified = True

    def has_free_shipping_first(self):
        return bool(self.request.session.get(self.FREE_SHIPPING_KEY))

    def set_free_shipping_first(self, active=True):
        if active:
            self.request.session[self.FREE_SHIPPING_KEY] = '1'
        else:
            self.request.session.pop(self.FREE_SHIPPING_KEY, None)
        self.request.session.modified = True

    def clear_free_shipping(self):
        if self.FREE_SHIPPING_KEY in self.request.session:
            del self.request.session[self.FREE_SHIPPING_KEY]
            self.request.session.modified = True

    def _track_line(self, key):
        from .cart_tracking import track_cart_line_added_or_updated
        track_cart_line_added_or_updated(self.request, key, self.cart.get(key))

    def _untrack_line(self, key):
        from .cart_tracking import track_cart_line_removed
        track_cart_line_removed(self.request, key)

    def _untrack_all(self):
        from .cart_tracking import track_cart_cleared
        track_cart_cleared(self.request)

    def get_coupon_code(self):
        if not self.is_coupon_applied():
            return ''
        return self.request.session.get(self.COUPON_KEY, '')

    def is_coupon_applied(self):
        return bool(self.request.session.get(self.COUPON_APPLIED_KEY))

    def set_coupon_code(self, code):
        self.request.session[self.COUPON_KEY] = code
        self.request.session[self.COUPON_APPLIED_KEY] = True
        self.request.session.modified = True

    def clear_coupon(self):
        for key in (self.COUPON_KEY, self.COUPON_APPLIED_KEY, self.COUPON_KEEP_KEY):
            if key in self.request.session:
                del self.request.session[key]
        self.request.session.modified = True

    def mark_coupon_keep_after_apply(self):
        self.request.session[self.COUPON_KEEP_KEY] = True
        self.request.session.modified = True

    def should_keep_coupon_on_cart_view(self):
        return bool(self.request.session.pop(self.COUPON_KEEP_KEY, False))

    def _refresh_catalog_prices(self, products, variants, available):
        changed = False
        for key, item in self.cart.items():
            product = products.get(item['product_id'])
            if item.get('promo_line') or item.get('timer_akcija') or not product:
                continue
            variation = variants.get(item['variation_id']) if item.get('variation_id') else None
            if item.get('variation_id') and variation is None:
                continue
            stock_sale = product.current_stock_sale_percent(variation, in_stock=available[key] > 0)
            running = bool(stock_sale or product.has_running_home_offer())
            if not running and not item.get('home_offer_price') and not (variation and variation.source_product_id):
                continue
            sku = variation or product
            if variation is not None:
                variation.artikal = product
            regular = sku.bazna_cijena
            price = _price_with_stock_sale(sku.price_before_stock_sale, regular, stock_sale)
            values = {
                'cijena': str(price), 'bazna_cijena': str(regular), 'na_akciji': price < regular,
                'home_offer_price': running,
                'discount_source': 'Katalog akcija (snižena cijena)' if price < regular else '',
            }
            if any(item.get(key) != value for key, value in values.items()):
                item.update(values)
                changed = True
        if changed:
            self.save()

    def __iter__(self):
        from .korpa_nudjenje import build_korpa_nudjenje_map
        from .plus_percent import offers_for_products

        products = {p.pk: p for p in Akcija.with_stock_sale_percent(Product.objects.filter(pk__in={
            item['product_id'] for item in self.cart.values()
        })).prefetch_related(Prefetch('varijacije', queryset=ProductVariation.objects.select_related('source_product')), Prefetch(
            'akcija_flash_lines', queryset=AkcijaFlashLine.objects.select_related('akcija').filter(akcija__aktivan=True),
        ))}
        variants = {v.pk: v for p in products.values() for v in p.varijacije.all()}
        available = self.availability(products=products, variants=variants)
        self._refresh_catalog_prices(products, variants, available)
        # Compute base total once (using raw prices from cart) for threshold-based discounts.
        base_total = sum(Decimal(it['cijena']) * it['quantity'] for it in self.cart.values())
        korpa_nudjenje_map = build_korpa_nudjenje_map(self)
        plus_percent_offers = offers_for_products(products.values())
        from .plus_percent import discounts_for_cart
        plus_discounts = discounts_for_cart(self.cart, plus_percent_offers, available)
        from .upsell import prime_quantity_deals
        prime_quantity_deals(products.values())
        conditions = {}
        for candidate in Akcija.objects.filter(tip=Akcija.Tip.USLOV, aktivan=True,
                artikal_id__in=products, popust_postotak__isnull=False, prag_korpe_km__isnull=False).order_by('redoslijed', '-id'):
            if candidate.artikal_id not in conditions and candidate.jos_traje():
                conditions[candidate.artikal_id] = candidate

        try:
            from .moj_klub import article_offer_price, plus_article_offers_for_user
            club_article_offers = plus_article_offers_for_user(getattr(self.request, 'user', None))
        except Exception:
            club_article_offers = {}

        for key, item in self.cart.items():
            item = item.copy()
            item['key'] = key
            item['plus_percent_offer'] = plus_percent_offers.get(item['product_id'])
            if 'varijacija_naziv' not in item:
                item['varijacija_naziv'] = (
                    item['naziv']
                    if item.get('variation_id') and item.get('naziv') != item.get('product_naziv')
                    else ''
                )
            if 'product_naziv' not in item:
                item['product_naziv'] = item.get('naziv', '')
            item['cijena_decimal'] = Decimal(item['cijena'])
            item['bazna_cijena_decimal'] = Decimal(item['bazna_cijena'])
            item['pakovanje_label'] = ''
            item['pakovanje_cijena_hint'] = ''
            item['pakovanje_komada'] = 0
            item['max_quantity'] = available.get(key, 0)
            item['sold_out'] = item['max_quantity'] <= 0

            # Compute deal if exists
            deal_info = None
            try:
                product = products.get(item['product_id'])
                if product:
                    deal_info = get_deal_info_for_cart_item(item, product)
                    pack_src = product
                    var_id = item.get('variation_id')
                    var = None
                    if var_id:
                        var = variants.get(var_id)
                        if var and var.je_pakovanje:
                            pack_src = var
                    if pack_src.je_pakovanje:
                        item['pakovanje_label'] = pack_src.pakovanje_label
                        item['pakovanje_cijena_hint'] = pack_src.pakovanje_cijena_hint
                        item['pakovanje_komada'] = pack_src.pakovanje_komada_prikaz
            except Exception:
                pass

            if deal_info and deal_info.get('has_discount'):
                item['ukupno_stavka'] = deal_info['deal_total']
                item['deal_info'] = deal_info
            else:
                item['ukupno_stavka'] = item['cijena_decimal'] * item['quantity']
                item['deal_info'] = deal_info if deal_info and deal_info.get('message') else None

            # Uslov prodaja: popust na jednu jedinicu kad ostatak korpe dostigne prag
            try:
                uslov = conditions.get(item['product_id'])
                if uslov:
                    pct = uslov.popust_postotak
                    threshold = uslov.prag_korpe_km
                    item['akcija_popup_discount'] = {
                        'percent': float(pct),
                        'threshold': float(threshold),
                        'akcija_id': uslov.id,
                    }
                    # Uslov prodaja: tačno 1 komad ovog artikla se NE računa u prag;
                    # ostatak korpe (ostali artikli + preostali komadi ovog) ide u prag.
                    # Primjer: 20 KM/kom, prag 50 KM, samo ovaj artikal:
                    #   3 kom → prag 40 KM (2×20), bez popusta;
                    #   4 kom → prag 60 KM (3×20), popust na 1 komad (4.).
                    qualifying_total = base_total - item['cijena_decimal']
                    if qualifying_total >= threshold and pct > 0:
                        disc_price = (item['cijena_decimal'] * (Decimal('1') - pct / Decimal('100'))).quantize(Decimal('0.01'))
                        item['ukupno_stavka'] = item['cijena_decimal'] * (item['quantity'] - 1) + disc_price
                        item['discounted_unit_price'] = disc_price
            except Exception:
                pass

            plus_action = plus_discounts.get(key)
            if plus_action and not item.get('promo_line'):
                original = item['cijena_decimal']
                discounted = (original * (Decimal('1') - plus_action.popust_postotak / Decimal('100'))).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
                total = discounted * item['quantity']
                if total < item['ukupno_stavka']:
                    item['plus_original_unit_price'] = original
                    item['plus_discount_percent'] = plus_action.popust_postotak
                    item['cijena_decimal'] = discounted
                    item['cijena'] = str(discounted)
                    item['ukupno_stavka'] = total
                    item['na_akciji'] = True
                    item['deal_info'] = None
                    item.pop('discounted_unit_price', None)
                    item.pop('akcija_popup_discount', None)
                    item['discount_percent'] = str(plus_action.popust_postotak)
                    item['discount_source'] = f'+ % akcija #{plus_action.pk} — uz drugi kupljeni artikal'

            # Moj Klub PLUS ponuda „Artikal %”: % se skida od redovne cijene (ako je to povoljnije).
            club_offer = club_article_offers.get(item['product_id'])
            if club_offer and not item.get('promo_line') and not item.get('sold_out'):
                regular = item['bazna_cijena_decimal']
                discounted = article_offer_price(club_offer, regular)
                total = discounted * item['quantity']
                if discounted > 0 and total < item['ukupno_stavka']:
                    item['club_plus_offer'] = club_offer
                    item['plus_original_unit_price'] = regular
                    item['plus_discount_percent'] = club_offer.postotak
                    item['cijena_decimal'] = discounted
                    item['cijena'] = str(discounted)
                    item['ukupno_stavka'] = total
                    item['na_akciji'] = True
                    item['deal_info'] = None
                    item.pop('discounted_unit_price', None)
                    item.pop('akcija_popup_discount', None)
                    item['discount_percent'] = str(club_offer.postotak)
                    item['discount_source'] = f'Moj Klub PLUS ponuda #{club_offer.pk} (−{club_offer.postotak}%)'

            nudjenje = korpa_nudjenje_map.get(item['product_id'])
            if nudjenje:
                item['korpa_nudjenje'] = nudjenje

            yield item

    def __len__(self):
        return sum(item['quantity'] for item in self.cart.values())

    @property
    def item_count(self):
        return len(self.cart)

    @property
    def ukupno(self):
        total = Decimal('0')
        for item in self:
            total += Decimal(str(item.get('ukupno_stavka', 0)))
        return total.quantize(Decimal('0.01'))

    @property
    def pdv_pregled(self):
        return izracunaj_pdv(self.ukupno)

    def sazetak(self, user=None):
        from .live_visitor_offer import registration_reward_coupon_code
        from .pricing import izracunaj_sazetak
        from .online_gift import (
            reward_discount_km,
            reward_discount_percent,
        )

        # Ručno primijenjeni kupon ima prioritet; inače legacy reg. % kupon.
        coupon_code = self.get_coupon_code()
        if not coupon_code:
            coupon_code = registration_reward_coupon_code(user)

        summary = izracunaj_sazetak(
            self.ukupno,
            user=user,
            coupon_code=coupon_code,
            cart_items=list(self),
            recovery_discount_percent=self.get_recovery_discount_percent(),
            prize_discount_percent=reward_discount_percent(self.request),
            prize_discount_km=reward_discount_km(self.request),
            viber_claims=self.request.session.get(self.VIBER_COUPON_CLAIMS_KEY, ()),
        )
        return summary

    def get_product_and_variation(self, item):
        # Stanje se ovdje ne provjerava preko na_stanju polja: varijacija povezana s artiklom
        # nosi zalihu na tom artiklu. Stvarnu količinu provjeravaju availability(),
        # remaining_stock() i rezervacija u magacinu.
        try:
            product = Product.objects.get(
                pk=item['product_id'], aktivan=True, sakriven_do_stanja=False,
            )
        except Product.DoesNotExist:
            return None, None
        variation = None
        if item.get('variation_id'):
            try:
                variation = ProductVariation.objects.get(
                    pk=item['variation_id'], artikal=product,
                )
            except ProductVariation.DoesNotExist:
                return None, None
        return product, variation
