import re
import secrets
from collections import defaultdict
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import F, Sum
from django.db.models.functions import Coalesce, Greatest
from django.utils import timezone

from .models import (
    Coupon, LoyaltyCard, LoyaltyPurchase, MojKlubBonus, MojKlubDnevnik, MojKlubPlusPonuda, MojKlubPostavke, Order,
)


# Početne vrijednosti; stvarni prag i stope su u MojKlubPostavke (admin → Podešavanja sistema).
PLUS_THRESHOLD = Decimal('300')
START_RATE = Decimal('1')
PLUS_RATE = Decimal('1.5')


def club_enabled(user):
    """Moj Klub je za kupce vidljiv samo superuserima dok traje testiranje (settings.MOJ_KLUB_SAMO_SUPERUSERI)."""
    if not getattr(settings, 'MOJ_KLUB_SAMO_SUPERUSERI', False):
        return True
    return bool(getattr(user, 'is_superuser', False))


def club_rules():
    """(prag za PLUS, START stopa, PLUS stopa) iz postavki."""
    settings_row = MojKlubPostavke.load()
    return settings_row.prag_plus, settings_row.stopa_start, settings_row.stopa_plus
REWARDS = {5: 150, 10: 250, 15: 500}  # početne vrijednosti; stvarne su u MojKlubPostavke


def club_rewards():
    return MojKlubPostavke.load().rewards

# Prelazak sa loyalty na Moj Klub: sve kupovine prije pokretanja (ukupan iznos) donose 1 ★ po 1 KM,
# a od pokretanja važi novi obračun (START / PLUS). HISTORY_START ostaje samo kao datum za testove.
_SARAJEVO = ZoneInfo('Europe/Sarajevo')
HISTORY_START = datetime(2026, 1, 1, tzinfo=_SARAJEVO)
DEFAULT_LAUNCH = datetime(2026, 12, 1, tzinfo=_SARAJEVO)


def club_launch():
    return getattr(settings, 'MOJ_KLUB_POCETAK', DEFAULT_LAUNCH)


def calculate_club_stars(amount, *, points_before=Decimal(0), rules=None):
    """Zvjezdice za jednu kupovinu: dio do praga po START stopi, ostatak po PLUS stopi."""
    threshold, start_rate, plus_rate = rules or club_rules()
    amount = max(Decimal('0.00'), amount)
    start_part = min(amount, max(Decimal(0), threshold - points_before))
    stars = start_part * start_rate + (amount - start_part) * plus_rate
    return stars.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)


def _replay(earnings, rewards, bonuses=()):
    """Računa Nivo bodove i zvjezdice iz historije.

    earnings: (datum, iznos, opis, izvor); rewards: (datum, cijena u zvjezdicama, naziv).
    """
    history = []
    points = Decimal(0)
    stars = Decimal('0.00')
    launch = club_launch()
    rules = club_rules()
    for date, amount, label, source in sorted(earnings, key=lambda earning: earning[0]):
        if date < launch:
            # Prenos dosadašnjih kupovina: koliko KM, toliko zvjezdica.
            earned = amount.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
            label = f'{label} · prenos kupovina'
        else:
            earned = calculate_club_stars(amount, points_before=points, rules=rules)
        points += amount
        stars += earned
        history.append({'date': date, 'label': label, 'stars': earned, 'amount': amount, 'source': source})
    for bonus in bonuses:
        date, amount, label = bonus[:3]
        points_delta = bonus[3] if len(bonus) > 3 else Decimal(0)
        vrsta = bonus[4] if len(bonus) > 4 else ''
        stars += amount
        points = max(Decimal(0), points + points_delta)
        history.append({
            'date': date, 'label': label, 'stars': Decimal(amount), 'amount': None,
            'source': 'bonus', 'points': points_delta, 'vrsta': vrsta,
        })
    for date, cost, label in rewards:
        stars -= cost
        history.append({'date': date, 'label': label, 'stars': -cost, 'amount': None, 'source': 'reward'})
    # Vrsta promjene + stanje zvjezdica nakon svake stavke (hronološki), pa prikaz od najnovije.
    history.sort(key=lambda entry: entry['date'])
    balance = Decimal('0.00')
    for entry in history:
        balance += entry['stars']
        entry['balance'] = max(Decimal('0.00'), balance)
        entry['kind'], entry['kind_label'] = _history_kind(entry)
    history.reverse()
    return points, max(Decimal('0.00'), stars), history


def _history_kind(entry):
    """(css klasa, natpis) za red u Istoriji zvjezdica."""
    source = entry['source']
    if source in ('online', 'store'):
        return 'earn', 'Zarađeno kupovinom'
    if source == 'reward':
        return 'spend', 'Potrošeno'
    vrsta = entry.get('vrsta') or ''
    if vrsta in ('registracija', 'rodjendan', 'recenzija'):
        return 'gift', 'Dodijeljeno'
    if entry['stars'] > 0:
        return 'add', 'Dodato'
    if entry['stars'] < 0:
        return 'remove', 'Oduzeto'
    return 'points', 'Korekcija Nivo bodova'


def _birthday_this_year(birthday, year):
    try:
        return birthday.replace(year=year)
    except ValueError:  # 29.2. u neprestupnoj godini
        return birthday.replace(year=year, day=28)


def grant_birthday_bonuses(cards):
    """Dodijeli rođendanske zvjezdice (jednom godišnje, na dan rođendana ili poslije) karticama kojima je rođendan prošao."""
    today = timezone.localdate()
    if timezone.now() < club_launch():
        return
    cards = [
        card for card in cards
        if card.datum_rodjenja and _birthday_this_year(card.datum_rodjenja, today.year) <= today
    ]
    if not cards:
        return
    amount = MojKlubPostavke.load().rodjendan_zvjezdice
    if not amount:
        return
    done = set(MojKlubBonus.objects.filter(
        kartica_id__in=[card.pk for card in cards], vrsta=MojKlubBonus.Vrsta.RODJENDAN, godina=today.year,
    ).values_list('kartica_id', flat=True))
    for card in cards:
        if card.pk in done:
            continue
        try:
            with transaction.atomic():
                MojKlubBonus.objects.create(
                    kartica=card, vrsta=MojKlubBonus.Vrsta.RODJENDAN, godina=today.year, zvjezdice=amount,
                )
        except IntegrityError:
            pass


def grant_registration_bonus(card):
    """Poklon zvjezdice kad nalog postane član (potvrda emaila) — jednom po kartici."""
    amount = MojKlubPostavke.load().registracija_zvjezdice
    if not amount or card.club_bonusi.filter(vrsta=MojKlubBonus.Vrsta.REGISTRACIJA).exists():
        return None
    try:
        with transaction.atomic():
            bonus = MojKlubBonus.objects.create(
                kartica=card, vrsta=MojKlubBonus.Vrsta.REGISTRACIJA,
                godina=timezone.localdate().year, zvjezdice=amount,
            )
            club_log(None, f'Novi član: {_member_name(card)} · +{amount} ★ za učlanjenje')
            return bonus
    except IntegrityError:
        return None


def _bonus_label(bonus):
    if bonus.vrsta == MojKlubBonus.Vrsta.RUCNO:
        return bonus.opis or 'Dodjela'
    if bonus.vrsta == MojKlubBonus.Vrsta.REGISTRACIJA:
        return bonus.get_vrsta_display()
    if bonus.vrsta == MojKlubBonus.Vrsta.RECENZIJA:
        return bonus.opis or bonus.get_vrsta_display()
    return f'{bonus.get_vrsta_display()} {bonus.godina}'


def _bonus_rows(card):
    bonuses = card.club_bonusi.all()
    if card.poeni_resetovani_at:
        bonuses = bonuses.filter(kreiran__gt=card.poeni_resetovani_at)
    return [(bonus.kreiran, bonus.zvjezdice, _bonus_label(bonus), bonus.nivo_bodovi, bonus.vrsta) for bonus in bonuses]


def _earnings_sources(card):
    orders = Order.objects.filter(
        korisnik_id=card.user_id, status=Order.Status.ZAVRSENA,
        exchange_for__isnull=True,
    ).annotate(earned_at=Coalesce('club_realized_at', 'kreirana'))
    purchases = card.evidentirane_kupovine.all()
    if card.poeni_resetovani_at:
        orders = orders.filter(earned_at__gt=card.poeni_resetovani_at)
        purchases = purchases.filter(kreirano__gt=card.poeni_resetovani_at)
    return orders, purchases


def club_points(user):
    """Trenutni Nivo bodovi kupca (0 ako nema karticu)."""
    if not getattr(user, 'is_authenticated', False):
        return Decimal(0)
    card = getattr(user, 'loyalty_kartica', None)
    if card is None:
        return Decimal(0)
    orders, purchases = _earnings_sources(card)
    online = orders.aggregate(amount=Sum(Greatest(F('ukupno') - F('dostava'), Decimal(0))))['amount'] or Decimal(0)
    store = purchases.aggregate(amount=Sum(Greatest('iznos', Decimal(0))))['amount'] or Decimal(0)
    corrections = card.club_bonusi.all()
    if card.poeni_resetovani_at:
        corrections = corrections.filter(kreiran__gt=card.poeni_resetovani_at)
    delta = corrections.aggregate(points=Sum('nivo_bodovi'))['points'] or Decimal(0)
    return max(Decimal(0), online + store + delta)


def club_status(card):
    grant_birthday_bonuses([card])
    orders, purchases = _earnings_sources(card)
    rewards = Coupon.objects.filter(vlasnik_id=card.user_id, club_stars_cost__gt=0)
    active = list(rewards.filter(
        aktivan=True, kreiran__gt=Coupon.club_activation_cutoff(),
    ).select_related('club_payment').defer(
        'club_payment__checkout_snapshot', 'club_payment__checkout_context',
    ).order_by('-kreiran', '-pk'))
    if card.poeni_resetovani_at:
        rewards = rewards.filter(kreiran__gt=card.poeni_resetovani_at)

    earnings = [
        (order.earned_at, max(Decimal(0), order.ukupno - order.dostava), f'Narudžba #{order.broj}', 'online')
        for order in orders.only('ukupno', 'dostava', 'broj')
    ]
    earnings.extend(
        (purchase.kreirano, max(Decimal(0), purchase.iznos), 'Radnja', 'store')
        for purchase in purchases.only('kreirano', 'iznos')
    )
    points, stars, history = _replay(
        earnings,
        [(reward.kreiran, reward.club_stars_cost, reward.naziv) for reward in rewards],
        _bonus_rows(card),
    )
    threshold, start_rate, plus_rate = club_rules()
    plus = points >= threshold
    reward_prices = club_rewards()
    cutoff = Coupon.club_activation_cutoff()
    offer_coupons = {
        offer_id: is_active and created > cutoff
        for offer_id, is_active, created in Coupon.objects.filter(
            vlasnik_id=card.user_id, club_offer__isnull=False,
        ).values_list('club_offer_id', 'aktivan', 'kreiran')
    }
    bought_offers = set(offer_coupons)
    offers = []
    for offer in (live_plus_offers(card) if plus else []):
        if offer.je_artikal:
            item = _article_offer_item(offer)
            if item:
                offers.append(item)
            continue
        regular = offer.redovna_zvjezdice or (None if offer.je_dostava else reward_prices.get(offer.postotak))
        offers.append({
            'offer': offer,
            'bought': offer.pk in bought_offers,
            'used': offer.pk in bought_offers and not offer_coupons[offer.pk],
            'missing': max(Decimal(0), offer.zvjezdice - stars),
            'remaining': max(Decimal(0), stars - offer.zvjezdice),
            'regular': regular if regular and regular > offer.zvjezdice else None,
            'saving': round((regular - offer.zvjezdice) * 100 / regular) if regular and regular > offer.zvjezdice else 0,
        })
    return {
        'points': points,
        'stars': stars,
        'plus': plus,
        'plus_threshold': threshold,
        'start_rate': start_rate,
        'plus_rate': plus_rate,
        'remaining': max(Decimal(0), threshold - points),
        'progress': int(min(100, points * 100 / threshold)) if threshold else 100,
        'rate': plus_rate if plus else start_rate,
        'active': active,
        'history': history,
        'rewards': [
            {
                'percent': percent, 'cost': cost,
                'missing': max(Decimal(0), cost - stars),
                'remaining': max(Decimal(0), stars - cost),
            }
            for percent, cost in club_rewards().items()
        ],
        'offers': offers,
    }


NEAR_PLUS_MARGIN = Decimal('60')


def _club_members(cards, *, restrict):
    """Nivo bodovi, zvjezdice i historija za više kartica sa 3 upita (isti obračun kao club_status)."""
    by_user = {card.user_id: card for card in cards}
    by_card = {card.pk: card for card in cards}
    earnings = defaultdict(list)
    rewards = defaultdict(list)

    orders = Order.objects.filter(
        korisnik__loyalty_kartica__isnull=False, status=Order.Status.ZAVRSENA,
        exchange_for__isnull=True,
    )
    purchases = LoyaltyPurchase.objects.all()
    coupons = Coupon.objects.filter(club_stars_cost__gt=0, vlasnik__loyalty_kartica__isnull=False)
    if restrict:
        orders = orders.filter(korisnik_id__in=list(by_user))
        purchases = purchases.filter(kartica_id__in=list(by_card))
        coupons = coupons.filter(vlasnik_id__in=list(by_user))

    orders = orders.annotate(earned_at=Coalesce('club_realized_at', 'kreirana')).values_list(
        'korisnik_id', 'earned_at', 'ukupno', 'dostava', 'broj',
    )
    for user_id, earned_at, ukupno, dostava, broj in orders.iterator():
        card = by_user.get(user_id)
        if card is None or (card.poeni_resetovani_at and earned_at <= card.poeni_resetovani_at):
            continue
        earnings[card.pk].append((earned_at, max(Decimal(0), ukupno - dostava), f'Narudžba #{broj}', 'online'))

    for card_id, kreirano, iznos in purchases.values_list('kartica_id', 'kreirano', 'iznos').iterator():
        card = by_card.get(card_id)
        if card is None or (card.poeni_resetovani_at and kreirano <= card.poeni_resetovani_at):
            continue
        earnings[card_id].append((kreirano, max(Decimal(0), iznos), 'Radnja', 'store'))

    for user_id, kreiran, cost, naziv in coupons.values_list('vlasnik_id', 'kreiran', 'club_stars_cost', 'naziv').iterator():
        card = by_user.get(user_id)
        if card is None or (card.poeni_resetovani_at and kreiran <= card.poeni_resetovani_at):
            continue
        rewards[card.pk].append((kreiran, cost, naziv))

    grant_birthday_bonuses(cards)
    bonuses = defaultdict(list)
    bonus_rows = MojKlubBonus.objects.all()
    if restrict:
        bonus_rows = bonus_rows.filter(kartica_id__in=list(by_card))
    for bonus in bonus_rows.iterator():
        card = by_card.get(bonus.kartica_id)
        if card is None or (card.poeni_resetovani_at and bonus.kreiran <= card.poeni_resetovani_at):
            continue
        bonuses[card.pk].append((bonus.kreiran, bonus.zvjezdice, _bonus_label(bonus), bonus.nivo_bodovi, bonus.vrsta))

    threshold, start_rate, plus_rate = club_rules()
    members = []
    events = []
    for card in cards:
        points, stars, history = _replay(earnings[card.pk], rewards[card.pk], bonuses[card.pk])
        member = {
            'card': card,
            'name': card.user.get_full_name() or card.user.email or card.user.username,
            'points': points,
            'stars': stars,
            'plus': points >= threshold,
            'remaining': max(Decimal(0), threshold - points),
        }
        members.append(member)
        events.extend({**entry, 'member': member} for entry in history)
    return members, events


def club_members(cards):
    """Moj Klub stanje za listu kartica (npr. rezultate pretrage): {card.pk: member}."""
    cards = list(cards)
    if not cards:
        return {}
    members, _events = _club_members(cards, restrict=True)
    return {member['card'].pk: member for member in members}


def club_overview(*, near_margin=NEAR_PLUS_MARGIN, top=5, recent_rewards=6):
    """Pregled Moj Klub programa za admin (sve kartice, bez upita po kartici)."""
    # Član Moj Klub = kartica + potvrđen email (aktivan nalog).
    cards = list(
        LoyaltyCard.objects.filter(user__is_active=True).select_related('user').only(
            'id', 'kod', 'user_id', 'poeni_resetovani_at', 'datum_rodjenja',
            'user__first_name', 'user__last_name', 'user__email', 'user__username',
        )
    )
    members, events = _club_members(cards, restrict=False)
    threshold, start_rate, plus_rate = club_rules()

    total = len(members)
    plus_count = sum(1 for member in members if member['plus'])
    plus_percent = round(plus_count * 100 / total) if total else 0
    reward_events = [event for event in events if event['source'] == 'reward']
    return {
        'total': total,
        'plus_count': plus_count,
        'plus_percent': plus_percent,
        'start_count': total - plus_count,
        'start_percent': 100 - plus_percent if total else 0,
        'stars_total': sum((member['stars'] for member in members), Decimal('0.00')),
        'spend_total': sum((member['points'] for member in members), Decimal(0)),
        'plus_threshold': threshold,
        'start_rate': start_rate,
        'plus_rate': plus_rate,
        'near_margin': near_margin,
        'near_plus': sorted(
            (member for member in members if not member['plus'] and member['remaining'] <= near_margin),
            key=lambda member: member['remaining'],
        ),
        'top': sorted(
            (member for member in members if member['points'] > 0),
            key=lambda member: member['points'], reverse=True,
        )[:top],
        'recent_rewards': sorted(reward_events, key=lambda event: event['date'], reverse=True)[:recent_rewards],
    }


@transaction.atomic
def activate_club_reward(card, percent):
    cost = club_rewards().get(percent)
    if cost is None:
        raise ValueError('Odaberite popust iz ponude Moj Klub.')
    card = LoyaltyCard.objects.select_for_update().get(pk=card.pk)
    status = club_status(card)
    if status['stars'] < cost:
        raise ValueError('Nemate dovoljno zvjezdica za ovaj popust.')
    coupon = Coupon.objects.create(
        vlasnik_id=card.user_id,
        kod=f'KLUB-{secrets.token_hex(7).upper()}',
        naziv=f'Moj Klub · {percent}% popusta',
        postotak=percent,
        club_stars_cost=cost,
    )
    club_log(None, f'Aktiviran kupon {percent}% · {_member_name(card)} · −{cost} ★')
    return coupon


def live_plus_offers(card=None):
    """Aktivne, neistekle PLUS ponude; s karticom samo one za sve PLUS članove ili dodijeljene toj kartici."""
    now = timezone.now()
    offers = MojKlubPlusPonuda.objects.filter(aktivna=True, pocetak__lte=now).select_related('artikal').prefetch_related('clanovi')
    result = []
    for offer in offers:
        if offer.kraj <= now:
            continue
        targeted = {member.pk for member in offer.clanovi.all()}
        if card is not None and targeted and card.pk not in targeted:
            continue
        result.append(offer)
    return result


def article_offer_price(offer, regular):
    """Cijena artikla u PLUS ponudi: redovna cijena umanjena za % ponude."""
    regular = Decimal(regular or 0)
    return (regular * (Decimal(100) - Decimal(offer.postotak)) / Decimal(100)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)


def _article_offer_item(offer):
    product = offer.artikal
    if product is None or not product.aktivan:
        return None
    regular = Decimal(product.katalog_bazna_cijena or 0)
    if regular <= 0:
        return None
    return {
        'offer': offer, 'article': True, 'product': product,
        'price_regular': regular, 'price_offer': article_offer_price(offer, regular),
        'bought': False, 'used': False, 'missing': Decimal(0), 'remaining': Decimal(0), 'regular': None, 'saving': offer.postotak,
    }


def plus_article_offers_for_user(user):
    """{product_id: ponuda} — PLUS „Artikal %” ponude koje važe za ovog kupca (samo PLUS nivo)."""
    if not getattr(user, 'is_authenticated', False) or not club_enabled(user):
        return {}
    card = getattr(user, 'loyalty_kartica', None)
    if card is None:
        return {}
    if not MojKlubPlusPonuda.objects.filter(vrsta=MojKlubPlusPonuda.Vrsta.ARTIKAL, aktivna=True, artikal__isnull=False).exists():
        return {}
    threshold, _start, _plus = club_rules()
    if club_points(user) < threshold:
        return {}
    result = {}
    for offer in live_plus_offers(card):
        if offer.je_artikal and offer.artikal_id and offer.artikal_id not in result:
            result[offer.artikal_id] = offer
    return result


@transaction.atomic
def activate_plus_offer(card, offer_id):
    card = LoyaltyCard.objects.select_for_update().get(pk=card.pk)
    offer = MojKlubPlusPonuda.objects.select_for_update().filter(pk=offer_id).first()
    if offer is None or not offer.u_toku:
        raise ValueError('Ova PLUS ponuda više nije dostupna.')
    members = offer.clanovi.all()
    if members.exists() and not members.filter(pk=card.pk).exists():
        raise ValueError('Ova PLUS ponuda više nije dostupna.')
    if offer.je_artikal:
        raise ValueError('Ovu PLUS ponudu koristite kupovinom artikla — popust se obračunava u korpi.')
    status = club_status(card)
    if not status['plus']:
        raise ValueError('PLUS ponuda je dostupna samo članovima nivoa PLUS.')
    if Coupon.objects.filter(vlasnik_id=card.user_id, club_offer=offer).exists():
        raise ValueError('Ovu PLUS ponudu ste već iskoristili.')
    if status['stars'] < offer.zvjezdice:
        raise ValueError('Nemate dovoljno zvjezdica za ovu ponudu.')
    if offer.je_dostava:
        club_log(None, f'Aktivirana PLUS ponuda besplatna dostava · {_member_name(card)} · −{offer.zvjezdice} ★')
        return Coupon.objects.create(
            vlasnik_id=card.user_id,
            kod=f'KLUB-{secrets.token_hex(7).upper()}',
            naziv=f'Moj Klub PLUS · {offer.naziv}',
            vrsta=Coupon.Vrsta.DOSTAVA,
            postotak=Decimal('0'),
            club_stars_cost=offer.zvjezdice,
            club_offer=offer,
        )
    club_log(None, f'Aktivirana PLUS ponuda {offer.postotak}% · {_member_name(card)} · −{offer.zvjezdice} ★')
    return Coupon.objects.create(
        vlasnik_id=card.user_id,
        kod=f'KLUB-{secrets.token_hex(7).upper()}',
        naziv=f'Moj Klub PLUS · {offer.naziv} · {offer.postotak}%',
        postotak=offer.postotak,
        club_stars_cost=offer.zvjezdice,
        club_offer=offer,
    )


def _plural(n, one, few, many):
    n = int(n)
    if n % 10 == 1 and n % 100 != 11:
        return one
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return few
    return many


def _num(value):
    """Broj u bosanskom formatu bez suvišnih decimala (1 / 1,5 / 1.000)."""
    value = Decimal(value).quantize(Decimal('0.01'))
    whole, _, frac = f'{value:.2f}'.partition('.')
    whole = f'{int(whole):,}'.replace(',', '.')
    frac = frac.rstrip('0')
    return f'{whole},{frac}' if frac else whole


def club_account_ui(club, *, settings_row=None, free_shipping_from=None):
    """Tekstovi za Moj Klub pregled na /nalog/ (sve iz baze i postavki)."""
    settings_row = settings_row or MojKlubPostavke.load()
    rate = club['rate']
    rate_word = 'zvjezdica' if rate == 1 else 'zvjezdice'
    active = len(club['active'])
    rewards = club['rewards']
    perks = [
        f'Skupljate {_num(rate)} {rate_word} za svaku potrošenu 1 KM',
        (f'Zvjezdice mijenjate za popuste do {rewards[-1]["percent"]}% i još mnogo drugih nagrada i pogodnosti'
         if rewards else 'Zvjezdice mijenjate za popuste i još mnogo drugih nagrada i pogodnosti'),
        'Trošenjem zvjezdica ne gubite nivo',
    ]
    if settings_row.rodjendan_zvjezdice:
        perks.append(f'Rođendanski poklon: {settings_row.rodjendan_zvjezdice} zvjezdica')
    plus_free_shipping = settings_row.plus_besplatna_dostava_od
    if club['plus'] and plus_free_shipping:
        perks.append(f'Besplatna dostava za narudžbe preko {_num(plus_free_shipping)} KM')
    elif free_shipping_from:
        perks.append(f'Besplatna dostava za narudžbe preko {_num(free_shipping_from)} KM')
    if club['plus']:
        perks.extend(['Rani pristup akcijama', 'PLUS ponude'])
    offers = len(club['offers'])
    history = club['history']
    last = history[0] if history else None
    threshold = club['plus_threshold']
    return {
        'rate': _num(rate),
        'rate_word': rate_word,
        'plus_rate': _num(club['plus_rate']),
        'start_rate': _num(club['start_rate']),
        'plus_rate_word': 'zvjezdica' if club['plus_rate'] == 1 else 'zvjezdice',
        'threshold': _num(threshold),
        'threshold_minus_one': _num(max(Decimal(0), threshold - 1)),
        'points': _num(club['points']),
        'remaining': _num(club['remaining']),
        'stars': _num(club['stars']),
        'active_count': active,
        'active_label': f'{active} {_plural(active, "aktivan kupon", "aktivna kupona", "aktivnih kupona")}' if active else '',
        'perks': perks,
        'perks_label': f'{len(perks)} {_plural(len(perks), "aktivna pogodnost", "aktivne pogodnosti", "aktivnih pogodnosti")}',
        'offers_label': (
            f'{offers} {_plural(offers, "dodijeljena ponuda", "dodijeljene ponude", "dodijeljenih ponuda")}'
            if offers else 'Trenutno nema dodijeljenih ponuda'
        ),
        'last_label': (
            f'Posljednja promjena: {"+" if last["stars"] > 0 else ""}{_num(last["stars"])} ★'
            if last else 'Još nema promjena'
        ),
        'reward_min': rewards[0]['percent'] if rewards else 0,
        'reward_max': rewards[-1]['percent'] if rewards else 0,
        'birthday_stars': settings_row.rodjendan_zvjezdice,
        'signup_stars': settings_row.registracija_zvjezdice,
        'free_shipping': _num(free_shipping_from) if free_shipping_from else '',
        'plus_free_shipping': _num(plus_free_shipping) if plus_free_shipping else '',
    }


def _member_name(card):
    user = card.user
    return user.get_full_name() or user.email or user.username


def club_log(user, text):
    """Upis u Moj Klub dnevnik (user = ko je napravio promjenu; None = sistem/kupac)."""
    MojKlubDnevnik.objects.create(korisnik=user if getattr(user, 'is_authenticated', False) else None, tekst=text[:300])


def grant_stars(cards, amount, reason, *, by=None):
    """Ručna dodjela (ili oduzimanje, amount < 0) zvjezdica karticama. Vraća broj kartica."""
    cards = list(cards)
    if not cards or not amount:
        return 0
    year = timezone.localdate().year
    MojKlubBonus.objects.bulk_create([
        MojKlubBonus(kartica=card, vrsta=MojKlubBonus.Vrsta.RUCNO, godina=year, zvjezdice=amount, opis=reason[:120])
        for card in cards
    ])
    target = _member_name(cards[0]) if len(cards) == 1 else f'{len(cards)} članova'
    club_log(by, f'Dodjela {"+" if amount > 0 else "−"}{abs(amount)} ★ · {target} · {reason}')
    return len(cards)


def active_member_cards():
    return LoyaltyCard.objects.filter(user__is_active=True).select_related('user', 'user__profil').only(
        'id', 'kod', 'user_id', 'poeni_resetovani_at', 'datum_rodjenja',
        'user__first_name', 'user__last_name', 'user__email', 'user__username',
        'user__profil__telefon', 'user__profil__grad',
    )


def club_member_rows():
    """Svi aktivni članovi s nivoom, bodovima, zvjezdicama i brojem kupovina (bulk upiti)."""
    from django.db.models import Count
    cards = list(active_member_cards())
    members, _events = _club_members(cards, restrict=False)
    threshold = club_rules()[0]
    orders = dict(
        Order.objects.filter(status=Order.Status.ZAVRSENA, exchange_for__isnull=True, korisnik__isnull=False)
        .values('korisnik_id').annotate(n=Count('id')).values_list('korisnik_id', 'n')
    )
    store = dict(
        LoyaltyPurchase.objects.values('kartica_id').annotate(n=Count('id')).values_list('kartica_id', 'n')
    )
    for member in members:
        card = member['card']
        profil = getattr(card.user, 'profil', None)
        member['email'] = card.user.email
        member['phone'] = getattr(profil, 'telefon', '') or ''
        member['city'] = getattr(profil, 'grad', '') or ''
        member['orders'] = orders.get(card.user_id, 0) + store.get(card.pk, 0)
        member['progress'] = int(min(100, member['points'] * 100 / threshold)) if threshold else 100
    members.sort(key=lambda member: member['name'].lower())
    return members


def correct_level_points(card, target, *, by=None):
    """Postavi Nivo bodove člana na zadanu vrijednost (korekcija se pamti kao zapis, zvjezdice ostaju iste)."""
    target = max(Decimal(0), Decimal(target)).quantize(Decimal('0.01'))
    current = club_status(card)['points']
    delta = target - current
    if not delta:
        return Decimal(0)
    MojKlubBonus.objects.create(
        kartica=card, vrsta=MojKlubBonus.Vrsta.RUCNO, godina=timezone.localdate().year,
        zvjezdice=0, nivo_bodovi=delta, opis=f'Korekcija Nivo bodova ({_num(current)} → {_num(target)})',
    )
    club_log(by, f'Nivo bodovi {_member_name(card)}: {_num(current)} → {_num(target)}')
    return delta


_LATIN = str.maketrans({'č': 'c', 'ć': 'c', 'š': 's', 'ž': 'z', 'đ': 'dj'})


def _plain(text):
    return (text or '').lower().translate(_LATIN)


def _phone_variants(digits):
    """061… / 38761… / 0038761… — sve varijante istog broja."""
    if not digits:
        return set()
    local = digits
    for prefix in ('00387', '387'):
        if local.startswith(prefix):
            local = '0' + local[len(prefix):]
            break
    return {digits, local, local.lstrip('0'), '387' + local.lstrip('0')}


def member_search_matches(member, query):
    """Pretraga članova: ime, email, grad, telefon ili kartica; brojevi bez obzira na razmake i +387."""
    card = member['card']
    text = _plain(' '.join([member['name'], member['email'] or '', member['city'], card.kod]))
    digits_haystack = {re.sub(r'\D', '', card.kod)} | _phone_variants(re.sub(r'\D', '', member['phone']))
    digits_haystack.discard('')
    query_digits = re.sub(r'\D', '', query)
    # Upit koji je samo broj (s razmacima, crticama, +): traži u telefonu i kartici.
    if query_digits and not re.sub(r'[\d\s+\-/().]', '', query):
        wanted = _phone_variants(query_digits) | {query_digits}
        return any(w and w in hay for w in wanted for hay in digits_haystack)
    # Inače: svaka riječ mora postojati (ime, prezime, email, grad, kartica; bez obzira na č/ć/š/ž/đ).
    return all(
        _plain(word) in text or (re.sub(r'\D', '', word) and any(re.sub(r'\D', '', word) in hay for hay in digits_haystack))
        for word in query.split()
    )


def customer_bought_product(user, product):
    """Kupac je naručio artikal (bez otkazanih i neplaćenih narudžbi)."""
    from .models import OrderItem
    return OrderItem.objects.filter(
        narudzba__korisnik=user, artikal=product,
    ).exclude(narudzba__status__in=[Order.Status.OTKAZANA, Order.Status.CEKA_PLACANJE]).exists()


REVIEW_BONUS_STARS = 5


@transaction.atomic
def sync_review_bonus(review):
    """Nagrada samo za ocjenu 5 ★: kupac dobija 5 ★ u Moj Klubu (jednom po recenziji, samo za naručene artikle).

    Ocjena ispod 5 ne daje ništa; promjena sa 5 na nižu ocjenu uklanja dodijeljenu nagradu.
    Vraća broj zvjezdica koje kupac sada ima za ovu recenziju (0 = nema nagrade).
    """
    from .loyalty import osiguraj_loyalty_karticu

    bonus = MojKlubBonus.objects.select_for_update().filter(recenzija=review).first()
    user = review.user
    eligible = (
        review.ocjena == 5 and club_enabled(user) and customer_bought_product(user, review.product)
    )
    if not eligible:
        if bonus is not None:
            bonus.delete()
        return 0
    if bonus is None:
        card = osiguraj_loyalty_karticu(user)
        MojKlubBonus.objects.create(
            kartica=card, vrsta=MojKlubBonus.Vrsta.RECENZIJA, recenzija=review,
            godina=timezone.localdate().year, zvjezdice=REVIEW_BONUS_STARS,
            opis=f'Recenzija: {review.product.naziv}'[:120],
        )
        club_log(None, f'Recenzija 5 ★: {_member_name(card)} · +{REVIEW_BONUS_STARS} ★ ({review.product.naziv[:60]})')
    return REVIEW_BONUS_STARS
