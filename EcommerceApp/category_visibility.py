from django.core.cache import cache

from .models import Category, Product, exclude_variation_sources

_CACHE_KEY = 'category_ids_with_products_v5'
_CACHE_TTL = 300  # 5 min — meni se rijetko mijenja


def get_category_ids_with_products():
    """Kategorije koje imaju barem jedan aktivan artikal (u sebi ili podstablu)."""
    cached = cache.get(_CACHE_KEY)
    if cached is not None:
        return cached

    product_category_ids = exclude_variation_sources(Product.objects.filter(
        aktivan=True,
        sakriven_do_stanja=False,
        kategorija_id__isnull=False,
    )).values_list('kategorija_id', flat=True).distinct()

    parent_map = dict(
        Category.objects.filter(aktivan=True).values_list('pk', 'roditelj_id')
    )

    populated = set()
    for category_id in product_category_ids:
        current = category_id
        while current:
            populated.add(current)
            current = parent_map.get(current)

    cache.set(_CACHE_KEY, populated, _CACHE_TTL)
    return populated


def invalidate_category_product_cache():
    cache.delete(_CACHE_KEY)
    cache.delete('category_ids_with_products_v1')
    cache.delete('category_ids_with_products_v2')
    cache.delete('category_ids_with_products_v3')
    cache.delete('category_ids_with_products_v4')
    cache.delete('nav_categories_tree_v1')
    cache.delete('nav_categories_tree_v2')


def filter_categories_with_products(queryset, populated_ids=None):
    populated_ids = populated_ids or get_category_ids_with_products()
    if not populated_ids:
        return queryset.none()
    return queryset.filter(pk__in=populated_ids)