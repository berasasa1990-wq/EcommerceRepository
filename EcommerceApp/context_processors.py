import re
from urllib.parse import quote

from django.conf import settings
from django.db.models import Count, Prefetch
from django.templatetags.static import static

from .cart import Cart
from .cart_recovery import get_active_cart_recovery_alert
from .social_proof import build_social_proof_context
from .category_visibility import filter_categories_with_products, get_category_ids_with_products
from .models import Akcija, Category, Product, SiteSettings, exclude_variation_sources
from .online_gift import active_reward_label
from .upsell import get_active_upsell_offer
from .utils.seo import absolute_url

_CONTACT_MESSAGE = 'Zdravo, imam pitanje sa opremazaribolov.ba'


def _phone_digits(phone):
    digits = re.sub(r'\D', '', phone or '')
    if digits.startswith('00'):
        digits = digits[2:]
    return digits


def _whatsapp_contact_url(phone):
    digits = _phone_digits(phone)
    if not digits:
        return ''
    return f'https://wa.me/{digits}?text={quote(_CONTACT_MESSAGE)}'


def _viber_contact_url(phone):
    digits = _phone_digits(phone)
    if not digits:
        return ''
    return f'viber://chat?number=%2B{digits}'


def _messenger_contact_url(page_slug):
    slug = (page_slug or '').strip().strip('/')
    if not slug:
        return ''
    if 'facebook.com/' in slug:
        slug = slug.rsplit('facebook.com/', 1)[-1].split('/')[0].split('?')[0]
    return f'https://m.me/{slug}'


def meta_pixel(request):
    return {
        'meta_pixel_id': getattr(settings, 'META_PIXEL_ID', ''),
        'meta_page_view_event_id': getattr(request, 'meta_page_view_event_id', None),
    }


def _build_nav_categories():
    """Meniji kategorija — skupo, pa se cache-ira."""
    from django.core.cache import cache

    cache_key = 'nav_categories_tree_v2'
    cached = cache.get(cache_key)
    if cached is not None:
        return cached

    populated_category_ids = get_category_ids_with_products()

    sub_subcategories = filter_categories_with_products(
        Category.objects.filter(aktivan=True, prikazi_u_meniju=True),
        populated_category_ids,
    ).order_by('redoslijed', 'naziv')

    subcategories = filter_categories_with_products(
        Category.objects.filter(aktivan=True, prikazi_u_meniju=True),
        populated_category_ids,
    ).order_by('redoslijed', 'naziv').prefetch_related(
        Prefetch('podkategorije', queryset=sub_subcategories),
    )

    categories = list(
        filter_categories_with_products(
            Category.objects.filter(
                roditelj__isnull=True, aktivan=True, prikazi_u_meniju=True,
            ),
            populated_category_ids,
        ).order_by('redoslijed', 'naziv').prefetch_related(
            Prefetch('podkategorije', queryset=subcategories),
        )
    )
    # Evaluiraj queryset sada (dok je DB topao) pa stavi u cache
    for cat in categories:
        list(cat.podkategorije.all())
        for sub in cat.podkategorije.all():
            list(sub.podkategorije.all())

    cache.set(cache_key, categories, 600)
    return categories


def _is_light_request_path(path: str) -> bool:
    """Putanje bez menija/popupova/marketing contexta (brži TTFB)."""
    path = path or ''
    if path.startswith(('/api/', '/uzivo/', '/static/', '/media/', '/admin/', '/nalog/magacin/', '/nalog/provjera-narudzbi/')):
        return True
    if path.startswith(('/sitemap', '/robots.txt', '/healthz', '/favicon', '/feeds/')):
        return True
    return False


def _attach_available_category_counts(categories):
    """Count available articles once per category, including its descendants."""
    parent_map = dict(Category.objects.values_list('pk', 'roditelj_id'))
    counts = {}
    rows = exclude_variation_sources(Product.objects.filter(
        aktivan=True, sakriven_do_stanja=False, na_stanju=True,
        stanje__gt=0, kategorija_id__isnull=False,
    )).values('kategorija_id').annotate(total=Count('pk'))
    for row in rows:
        current, visited = row['kategorija_id'], set()
        while current and current not in visited:
            visited.add(current)
            counts[current] = counts.get(current, 0) + row['total']
            current = parent_map.get(current)

    # The menu prefetches three levels; avoid loading relations beyond them.
    for category in categories:
        category.available_product_count = counts.get(category.pk, 0)
        for sub in category.podkategorije.all():
            sub.available_product_count = counts.get(sub.pk, 0)
            for child in sub.podkategorije.all():
                child.available_product_count = counts.get(child.pk, 0)


def _cached_popup_akcije():
    """Lista aktivnih popup akcija — cache 30s (filter po useru ostaje u Pythonu)."""
    from django.core.cache import cache

    cache_key = 'active_popup_akcije_v3'
    cached = cache.get(cache_key)
    if cached is not None:
        return cached
    if not Akcija.POPUP_TIPS:
        cache.set(cache_key, [], 60)
        return []
    rows = list(
        Akcija.objects.filter(
            aktivan=True,
            tip__in=Akcija.POPUP_TIPS,
        ).select_related(
            'artikal', 'artikal__brend', 'kategorija',
        ).prefetch_related(
            'bundle_artikli',
            'bundle_lines__product',
            'qty_tiers',
        ).order_by('redoslijed', '-id')[:20]
    )
    cache.set(cache_key, rows, 60)
    return rows


def _cats_sidebar_open(request):
    """The shared header opens categories only on request."""
    return False


def _header_categories():
    categories = _build_nav_categories()
    _attach_available_category_counts(categories)
    return categories


def nav_categories(request):
    # Jeftin path za API / sitemap / health — manje posla na svakom requestu
    path = getattr(request, 'path', '') or ''
    is_light = _is_light_request_path(path)
    staff_edit_mode = bool(
        getattr(request, 'user', None)
        and request.user.is_authenticated
        and request.user.is_superuser
        and getattr(request, 'session', {}).get('staff_edit_mode')
    )

    if is_light:
        try:
            site_settings = SiteSettings.load()
        except Exception:
            site_settings = SiteSettings()
        has_site_header = path.startswith(('/nalog/magacin/', '/nalog/provjera-narudzbi/'))
        contact_phone = (
            (site_settings.kontakt_telefon or settings.STORE_PHONE or '').strip()
            if has_site_header else ''
        )
        return {
            'site_url': settings.SEO_CANONICAL_URL,
            'site_brand': 'Carpologija BH',
            'site_og_image_url': '',
            'nav_categories': _header_categories if has_site_header else [],
            'site_settings': site_settings,
            'cart_count': (lambda: len(Cart(request))) if has_site_header and hasattr(request, 'session') else 0,
            'active_akcija': None,
            'active_popup': None,
            'popup_queue': [],
            'active_upsell_offer': None,
            'cart_recovery_alert': None,
            'cart_abandon_exit': None,
            'cart_exit_popup': None,
            'online_gift_reward_label': None,
            'search_query': '',
            'contact_phone': contact_phone,
            'contact_phone_digits': _phone_digits(contact_phone),
            'contact_whatsapp_url': '',
            'contact_viber_url': '',
            'contact_messenger_url': '',
            'theme_ui': site_settings.get_theme_ui if has_site_header else {},
            'social_proof': None,

            'staff_edit_mode': has_site_header and staff_edit_mode,
            'organization_json_ld': '',
            'website_json_ld': '',
            'cats_sidebar_open': False,
        }

    categories = _header_categories()

    cart = Cart(request)

    popup_queue = []
    active_akcija = None
    for akcija in _cached_popup_akcije():
        if akcija.je_popup() and akcija.prikazi_korisniku(request.user, request=request):
            popup_queue.append(akcija)

    popup_queue.sort(
        key=lambda a: (a.popup_delay_seconds or 0, a.redoslijed, -a.id),
    )
    active_akcija = popup_queue[0] if popup_queue else None

    try:
        site_settings = SiteSettings.load()
    except Exception:
        site_settings = SiteSettings()

    contact_phone = (getattr(site_settings, 'kontakt_telefon', None) or settings.STORE_PHONE or '').strip()
    messenger_page = (
        getattr(site_settings, 'kontakt_messenger', None)
        or getattr(settings, 'MESSENGER_PAGE', '')
        or 'opremazaribolov.ba'
    ).strip()

    try:
        theme_ui = site_settings.get_theme_ui()
    except Exception:
        theme_ui = {
            'css_vars': '',
            'kontakt_prikazi_whatsapp': True,
            'kontakt_prikazi_viber': True,
            'kontakt_prikazi_messenger': True,
        }

    contact_whatsapp_url = (
        _whatsapp_contact_url(contact_phone)
        if theme_ui.get('kontakt_prikazi_whatsapp', True)
        else ''
    )
    contact_viber_url = (
        _viber_contact_url(contact_phone)
        if theme_ui.get('kontakt_prikazi_viber', True)
        else ''
    )
    contact_messenger_url = (
        _messenger_contact_url(messenger_page)
        if theme_ui.get('kontakt_prikazi_messenger', True)
        else ''
    )

    cart_abandon_exit = None
    cart_exit_popup = None
    active_upsell = None
    cart_recovery = None
    gift_label = None
    social_proof = None

    # Exit popups were removed from base.html; do not resolve products or
    # modify the session for UI that is no longer rendered.
    active_upsell = get_active_upsell_offer(request)
    cart_recovery = get_active_cart_recovery_alert(request, cart)
    gift_label = active_reward_label(request)
    social_proof = build_social_proof_context(request)

    # SEO JSON-LD — cache (isti za sve HTML stranice)
    organization_json_ld = ''
    website_json_ld = ''
    try:
        from django.core.cache import cache
        from .utils.seo import json_ld, organization_json_ld as _org_ld, website_json_ld as _web_ld
        org_key = 'seo_org_json_ld_carpologija_v1'
        web_key = 'seo_web_json_ld_carpologija_v1'
        organization_json_ld = cache.get(org_key)
        website_json_ld = cache.get(web_key)
        if organization_json_ld is None or website_json_ld is None:
            organization_json_ld = json_ld(_org_ld(site_settings))
            website_json_ld = json_ld(_web_ld(site_settings))
            cache.set(org_key, organization_json_ld, 300)
            cache.set(web_key, website_json_ld, 300)
    except Exception:
        pass

    return {
        'site_url': settings.SEO_CANONICAL_URL,
        'site_brand': 'Carpologija BH',
        # Dijeljeni linkovi uvijek nose Carpologija BH identitet, a ne staru
        # Oprema za ribolov OG sliku iz podešavanja.
        'site_og_image_url': absolute_url(
            site_settings.logo.url if site_settings.logo else static('img/carpologija-nav-logo.jpg')
        ),
        'nav_categories': categories,
        'site_settings': site_settings,
        'cart_count': len(cart),
        'active_akcija': active_akcija,
        'active_popup': active_akcija,
        'popup_queue': popup_queue,
        'active_upsell_offer': active_upsell,
        'cart_recovery_alert': cart_recovery,
        'cart_abandon_exit': cart_abandon_exit,
        'cart_exit_popup': cart_exit_popup,
        'online_gift_reward_label': gift_label,
        'search_query': (
            ''
            if (request.path or '').startswith('/nalog/magacin/')
            else request.GET.get('q', '').strip()
        ),
        'contact_phone': contact_phone,
        'contact_phone_digits': _phone_digits(contact_phone),
        'contact_whatsapp_url': contact_whatsapp_url,
        'contact_viber_url': contact_viber_url,
        'contact_messenger_url': contact_messenger_url,
        'theme_ui': theme_ui,
        'social_proof': social_proof,
        'staff_edit_mode': staff_edit_mode,
        'organization_json_ld': organization_json_ld,
        'website_json_ld': website_json_ld,
        'cats_sidebar_open': _cats_sidebar_open(request),
        'turnstile_site_key': getattr(settings, 'TURNSTILE_SITE_KEY', '') or '',
    }


def moj_klub(request):
    from django.utils import timezone

    from .moj_klub import club_enabled
    today = timezone.localdate()

    def signup_stars():
        # Poziva se samo ako šablon koristi vrijednost (bez upita na ostalim stranicama).
        from .models import MojKlubPostavke
        return MojKlubPostavke.load().registracija_zvjezdice

    return {
        'mk_enabled': club_enabled(getattr(request, 'user', None)),
        'mk_signup_stars': signup_stars,
        # Novogodišnji ukrasi u headeru: od 1. decembra do 15. januara.
        'ny_active': today.month == 12 or (today.month == 1 and today.day <= 15),
        # Ukrasi u headeru i donjoj traci (telefon) isključeni; Moj Klub i dalje koristi ny_active.
        'ny_site_decor': False,
    }


def csrf_settings(request):
    return {'csrf_cookie_name': settings.CSRF_COOKIE_NAME}
