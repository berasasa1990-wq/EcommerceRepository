"""Live warehouse availability shared by storefront rendering and cart limits."""
from copy import copy
from .models import Akcija, AkcijaFlashLine, Product, WarehouseStock, ProductVariation


def stock_item(product, variation=None):
    """Resolve a catalog selection to the SKU used for stock and fulfillment."""
    source = variation.price_source if variation is not None else None
    if (source is not None and source.pk != product.pk and not source.is_set and not source.samo_varijacije
            and not variation.magacin_zalihe.exists() and not source.varijacije.exists()):
        return source, None
    return product, variation


def warehouse_quantities(products):
    from .magacin import is_ignored_stock_location
    tracked, quantities = set(), {}
    for row in WarehouseStock.objects.filter(product_id__in=products).select_related('location'):
        tracked.add(row.product_id)
        if not row.location.aktivan or is_ignored_stock_location(row.location):
            continue
        sku = (row.product_id, row.variation_id)
        quantities[sku] = quantities.get(sku, 0) + max(0, int(row.kolicina or 0) - max(0, int(row.rezervisano or 0)))
    return tracked, quantities


def available_quantity(product, variation, tracked, quantities):
    if product.is_set:
        from .product_sets import set_stock_totals
        return set_stock_totals(product)['dostupno']
    if product.samo_varijacije and variation is None:
        return 0
    if product.pk in tracked or product.magacin_sync_at:
        return quantities.get((product.pk, variation.pk if variation else None), 0)
    target = variation or product
    return max(0, int(target.stanje or 0)) if target.na_stanju else 0


def sku_quantity(product, variation=None):
    product, variation = stock_item(product, variation)
    tracked, quantities = warehouse_quantities([product.pk])
    return available_quantity(product, variation, tracked, quantities)


def storefront_products(products, *, refresh_prices=True):
    """Return fresh presentation copies, never overwrite persisted catalog fields.

    Cached home-page objects are not trusted for quantities or prices.
    Current prices, offers, stocks and variants are read in batches.
    Only callers with products freshly selected in this request may skip the
    price reread; cached cards must keep the default.
    """
    products = list(products)
    if not products:
        return []
    ids = [product.pk for product in products]
    fields = ['pk', 'stock_sale_percent']
    if refresh_prices:
        fields.extend(['cijena', 'akcijska_cijena', 'akcija_do', 'stanje', 'na_stanju', 'magacin_sync_at', 'is_set', 'samo_varijacije'])
    prices = {
        row['pk']: row
        for row in Akcija.with_stock_sale_percent(Product.objects.filter(pk__in=ids)).values(*fields)
    }
    offers = {}
    for line in AkcijaFlashLine.objects.filter(product_id__in=ids, akcija__aktivan=True).select_related('akcija'):
        offers.setdefault(line.product_id, []).append(line)
    variants = {}
    stock_sources = {}
    for variant in ProductVariation.objects.filter(artikal_id__in=ids).select_related('artikal', 'source_product').order_by('redoslijed', 'id'):
        variants.setdefault(variant.artikal_id, []).append(variant)
        source, stock_variant = stock_item(variant.artikal, variant)
        if stock_variant is None:
            stock_sources[variant.pk] = source
    tracked, quantities = warehouse_quantities(set(ids) | {source.pk for source in stock_sources.values()})
    product_quantities = {}
    for (product_id, _), quantity in quantities.items():
        product_quantities[product_id] = product_quantities.get(product_id, 0) + quantity
    result = []
    for original in products:
        product = copy(original)
        product.stock_sale_percent = None
        product._prefetched_objects_cache = dict(getattr(original, '_prefetched_objects_cache', {}))
        for field, value in prices.get(product.pk, {}).items():
            if field != 'pk':
                setattr(product, field, value)
        product._prefetched_objects_cache['akcija_flash_lines'] = offers.get(product.pk, [])
        own_variants = variants.get(product.pk, [])
        managed = product.pk in tracked or bool(product.magacin_sync_at)
        if product.is_set:
            from .product_sets import set_stock_totals
            qty = set_stock_totals(product)['dostupno']
        elif managed:
            qty = product_quantities.get(product.pk, 0)
        else:
            qty = max(0, product.stanje) if product.na_stanju else 0
        product.stanje, product.na_stanju = qty, qty > 0
        for variant in own_variants:
            source = stock_sources.get(variant.pk)
            if source is not None:
                variant.stanje = available_quantity(source, None, tracked, quantities)
                variant.na_stanju = variant.stanje > 0
            elif managed:
                variant.stanje = quantities.get((product.pk, variant.pk), 0)
                variant.na_stanju = variant.stanje > 0
            variant.artikal = product
        if product.samo_varijacije and not product.is_set:
            available_by_sku = {}
            for variant in own_variants:
                source = stock_sources.get(variant.pk)
                sku = ('product', source.pk) if source else ('variation', variant.pk)
                available_by_sku[sku] = variant.stanje if variant.na_stanju else 0
            product.stanje = sum(available_by_sku.values())
            product.na_stanju = product.stanje > 0
        variant_qs = ProductVariation.objects.filter(artikal_id=product.pk).order_by('redoslijed', 'id')
        variant_qs._result_cache = own_variants
        variant_qs._prefetch_done = True
        product._prefetched_objects_cache['varijacije'] = variant_qs
        result.append(product)
    return result
