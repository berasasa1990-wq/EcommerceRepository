from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .loyalty import validiraj_kupon
from .models import CardPayment, Coupon, LoyaltyCard, LoyaltyPurchase, MojKlubPostavke, Order, Product, SiteSettings
from .moj_klub import HISTORY_START, activate_club_reward, club_status
from .pricing import izracunaj_sazetak


@override_settings(MOJ_KLUB_POCETAK=HISTORY_START, MOJ_KLUB_SAMO_SUPERUSERI=False, STORAGES={
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
})
class MojKlubTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('club-member', 'club@example.com')
        self.card = LoyaltyCard.objects.create(user=self.user, kod='519210', barkod='519210')
        self.client.force_login(self.user)

    def test_stars_count_paid_items_on_realization_and_use_plus_rate_for_later_purchases(self):
        LoyaltyPurchase.objects.create(kartica=self.card, iznos=Decimal('250'))
        order = Order.objects.create(
            korisnik=self.user, medjuzbir=Decimal('60'), ukupno=Decimal('55'),
            dostava=Decimal('5'), status=Order.Status.NOVA,
        )
        self.assertEqual(club_status(self.card)['points'], 250)
        order.status = Order.Status.ZAVRSENA
        order.save(update_fields=['status'])
        LoyaltyPurchase.objects.create(kartica=self.card, iznos=Decimal('20.01'))
        LoyaltyPurchase.objects.create(kartica=self.card, iznos=Decimal('0.01'))

        status = club_status(self.card)
        self.assertTrue(status['plus'])
        self.assertEqual(status['points'], Decimal('320.02'))
        self.assertEqual(status['stars'], Decimal('330.04'))
        self.assertEqual(status['history'][0]['stars'], Decimal('0.02'))
        self.assertEqual(status['history'][1]['stars'], Decimal('30.02'))
        response = self.client.get(reverse('account'))
        self.assertContains(response, '<b>330,04 <span class="zv">★</span></b>')
        self.assertContains(response, 'data-club-open="club-account-barcode"')
        self.assertContains(self.client.get(reverse('account_loyalty_barcode')), b'PNG')
        self.assertEqual(self.client.get(reverse('account_loyalty_barcode')).headers['Content-Type'], 'image/png')

    def test_coupon_activation_is_private_and_keeps_level(self):
        LoyaltyPurchase.objects.create(kartica=self.card, iznos=Decimal('350'))
        url = reverse('account')
        response = self.client.post(url, {'action': 'activate_club_reward', 'percent': '15'}, follow=True)
        self.assertContains(response, 'Nemate dovoljno zvjezdica')
        response = self.client.post(url, {'action': 'activate_club_reward', 'percent': '5'}, follow=True)
        self.assertContains(response, 'Moj Klub kupon je aktiviran i dostupan u korpi.')
        status = club_status(self.card)
        self.assertEqual(status['stars'], 225)  # 300 + 50 × 1,5 − 150
        self.assertEqual(status['points'], 350)
        self.assertTrue(status['plus'])
        second = activate_club_reward(self.card, 5)
        self.assertEqual(club_status(self.card)['stars'], 75)
        self.assertEqual(len(club_status(self.card)['active']), 2)
        self.assertNotEqual(second.kod, status['active'][0].kod)

        settings = SiteSettings.load()
        settings.dostava_cijena = Decimal('5')
        settings.besplatna_dostava_od = Decimal('100')
        settings.save()
        summary = izracunaj_sazetak(Decimal('50'), user=self.user, coupon_code=status['active'][0].kod)
        self.assertEqual(summary['kupon_popust'], Decimal('2.50'))
        self.assertEqual(summary['dostava'], Decimal('5'))
        self.assertEqual(summary['club_stars_estimate'], Decimal('71.25'))
        summary = izracunaj_sazetak(Decimal('20.01'), user=self.user)
        self.assertEqual(summary['club_stars_estimate'], Decimal('30.02'))
        self.assertEqual(izracunaj_sazetak(Decimal('110'), user=self.user)['dostava'], Decimal('0.00'))
        self.assertEqual(izracunaj_sazetak(Decimal('110'))['dostava'], Decimal('0.00'))

        outsider = User.objects.create_user('another-member')
        summary = izracunaj_sazetak(Decimal('50'), user=outsider, coupon_code=status['active'][0].kod)
        self.assertFalse(summary['kupon_primijenjen'])

    def test_free_shipping_threshold_200_for_plus_and_250_for_others(self):
        settings = SiteSettings.load()
        settings.dostava_cijena = Decimal('11')
        settings.besplatna_dostava_od = Decimal('250')
        settings.save()
        postavke = MojKlubPostavke.load()
        postavke.plus_besplatna_dostava_od = Decimal('200')
        postavke.save()

        # START član (ispod praga za PLUS): besplatno tek od 250 KM
        self.assertEqual(izracunaj_sazetak(Decimal('220'), user=self.user)['dostava'], Decimal('11.00'))
        self.assertEqual(izracunaj_sazetak(Decimal('250'), user=self.user)['dostava'], Decimal('0.00'))
        # Gost: 250 KM
        self.assertEqual(izracunaj_sazetak(Decimal('220'))['dostava'], Decimal('11.00'))
        self.assertEqual(izracunaj_sazetak(Decimal('250'))['dostava'], Decimal('0.00'))

        # PLUS član: besplatno od 200 KM
        LoyaltyPurchase.objects.create(kartica=self.card, iznos=Decimal('350'))
        self.assertEqual(izracunaj_sazetak(Decimal('199.99'), user=self.user)['dostava'], Decimal('11.00'))
        summary = izracunaj_sazetak(Decimal('200'), user=self.user)
        self.assertEqual(summary['dostava'], Decimal('0.00'))
        self.assertEqual(summary['besplatna_dostava_od'], Decimal('200.00'))
        self.assertTrue(summary['besplatna_dostava_plus'])
        self.assertEqual(summary['ukupno'], Decimal('200.00'))

    def test_coupon_skips_sale_items_and_stars_use_paid_price_without_shipping(self):
        LoyaltyPurchase.objects.create(kartica=self.card, iznos=Decimal('350'))  # PLUS: 1 KM = 1,5 ★
        coupon = activate_club_reward(self.card, 5)
        settings = SiteSettings.load()
        settings.dostava_cijena = Decimal('5')
        settings.besplatna_dostava_od = Decimal('1000')
        settings.save()
        cart_items = [
            {'cijena_decimal': Decimal('80'), 'bazna_cijena_decimal': Decimal('100'), 'quantity': 1},  # sniženo
            {'cijena_decimal': Decimal('50'), 'bazna_cijena_decimal': Decimal('50'), 'quantity': 1},
        ]
        summary = izracunaj_sazetak(Decimal('130'), user=self.user, coupon_code=coupon.kod, cart_items=cart_items)
        self.assertEqual(summary['kupon_popust'], Decimal('2.50'))  # 5% samo na 50 KM (nije sniženo)
        self.assertEqual(summary['dostava'], Decimal('5'))
        self.assertEqual(summary['ukupno'], Decimal('132.50'))
        # zvjezdice: (80 sniženo + 50 − 2,50 kupon) × 1,5 — bez dostave
        self.assertEqual(summary['club_stars_estimate'], Decimal('191.25'))

        sale_only = [{'cijena_decimal': Decimal('80'), 'bazna_cijena_decimal': Decimal('100'), 'quantity': 1}]
        summary = izracunaj_sazetak(Decimal('80'), user=self.user, coupon_code=coupon.kod, cart_items=sale_only)
        self.assertEqual(summary['kupon_popust'], Decimal('0.00'))
        self.assertEqual(summary['club_stars_estimate'], Decimal('120.00'))

    def test_club_coupon_expires_at_30_days_without_refunding_stars(self):
        LoyaltyPurchase.objects.create(kartica=self.card, iznos=Decimal('160'))
        coupon = activate_club_reward(self.card, 5)
        expires_at = coupon.kreiran + timedelta(days=30)
        self.assertEqual(coupon.club_vrijedi_do, expires_at)
        self.assertContains(self.client.get(reverse('account')), 'Važi do')

        with patch('EcommerceApp.models.timezone.now', return_value=expires_at - timedelta(seconds=1)):
            self.assertEqual(validiraj_kupon(coupon.kod, self.user, webshop=True), (coupon, None))
            self.assertEqual(club_status(self.card)['active'], [coupon])

        with patch('EcommerceApp.models.timezone.now', return_value=expires_at):
            self.assertEqual(
                validiraj_kupon(coupon.kod, self.user, webshop=True),
                (None, 'Moj Klub kupon je istekao.'),
            )
            status = club_status(self.card)
            self.assertEqual(status['active'], [])
            self.assertEqual(status['stars'], Decimal('10.00'))

        Coupon.objects.filter(pk=coupon.pk).update(kreiran=timezone.now() - timedelta(days=30))
        self.assertNotContains(self.client.get(reverse('account')), coupon.kod)

    def test_total_stars_display_keeps_two_decimals(self):
        purchase = LoyaltyPurchase.objects.create(kartica=self.card, iznos=Decimal('233.48'))
        for amount in ('233.48', '233.50', '233.51'):
            with self.subTest(amount=amount):
                LoyaltyPurchase.objects.filter(pk=purchase.pk).update(iznos=Decimal(amount))
                response = self.client.get(reverse('account'))
                self.assertContains(response, f"{amount.replace('.', ',')} ★")
                self.assertEqual(response.context['club']['stars'], Decimal(amount))

    def test_storefront_uses_club_coupons_instead_of_permanent_card_discounts(self):
        Coupon.objects.create(
            vlasnik=self.user, loyalty_kartica=self.card, automatski=True, kod=self.card.kod,
            postotak=Decimal('3'),
        )
        summary = izracunaj_sazetak(Decimal('50'), user=self.user, coupon_code=self.card.kod)
        self.assertFalse(summary['kupon_primijenjen'])

    def test_cart_activation_reserves_coupon_until_card_payment_is_completed(self):
        from .views_monri import complete_verified_payment

        product = Product.objects.create(naziv='Moj Klub artikal', cijena=Decimal('20'), stanje=5, na_stanju=True)
        LoyaltyPurchase.objects.create(kartica=self.card, iznos=Decimal('150'))
        self.client.post(reverse('add_to_cart', args=[product.slug]), {'quantity': 1})
        response = self.client.get(reverse('cart'))
        self.assertContains(response, 'Utroši zvjezdice')
        self.assertContains(response, 'Potvrda aktivacije')
        self.assertContains(response, 'Nakon realizacije ove narudžbe imaćete <strong>170,00 zvjezdica</strong> <span>(150,00 sada + 20,00 ova narudžba)</span>')
        response = self.client.post(reverse('account'), {
            'action': 'activate_club_reward', 'percent': '5', 'return_to': 'cart',
        }, follow=True)
        self.assertEqual(response.context['summary']['kupon_popust'], Decimal('1'))

        with patch('EcommerceApp.monri.configured', return_value=True):
            response = self.client.post(reverse('checkout'), {
                'ime_prezime': 'Test Kupac', 'telefon': '061123456', 'email': self.user.email,
                'adresa': 'Ulica 1', 'grad': 'Sarajevo', 'postanski_broj': '71000', 'payment_method': 'card',
            })
        payment = CardPayment.objects.get()
        self.assertRedirects(response, reverse('monri_start', args=[payment.token]), fetch_redirect_response=False)
        active, = club_status(self.card)['active']
        self.assertEqual(active.club_payment_id, payment.pk)
        pending = izracunaj_sazetak(Decimal('20'), user=self.user, coupon_code=active.kod)
        self.assertFalse(pending['kupon_primijenjen'])

        with patch('EcommerceApp.magacin.reserve_web_order_stock'):
            complete_verified_payment(payment, 'test-payment')
        self.assertEqual(payment.order.kupon_kod, active.kod)
        self.assertEqual(club_status(self.card)['active'], [])

    def test_cart_can_select_an_existing_coupon_or_activate_another(self):
        product = Product.objects.create(naziv='Artikal za izbor kupona', cijena=Decimal('40'), stanje=5, na_stanju=True)
        LoyaltyPurchase.objects.create(kartica=self.card, iznos=Decimal('600'))
        existing = activate_club_reward(self.card, 5)
        self.client.post(reverse('add_to_cart', args=[product.slug]), {'quantity': 1})
        response = self.client.get(reverse('cart'))
        self.assertContains(response, 'Aktivni kuponi (1)')
        self.assertContains(response, existing.kod)
        self.assertContains(response, 'id="club-confirm-10"')

        response = self.client.post(reverse('account'), {
            'action': 'activate_club_reward', 'percent': '10', 'return_to': 'cart',
        }, follow=True)
        self.assertEqual(response.context['summary']['kupon_popust'], Decimal('4'))
        self.assertEqual(club_status(self.card)['stars'], 350)  # 300 + 300 × 1,5 − 150 − 250

        response = self.client.post(reverse('apply_coupon'), {'kod': existing.kod}, follow=True)
        self.assertEqual(response.context['summary']['kupon_popust'], Decimal('2'))
        self.assertEqual(club_status(self.card)['stars'], 350)


@override_settings(MOJ_KLUB_POCETAK=HISTORY_START, MOJ_KLUB_SAMO_SUPERUSERI=False, STORAGES={
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
})
class MojKlubAdminOverviewTests(TestCase):
    def setUp(self):
        self.staff = User.objects.create_user('club-staff', 'staff@example.com', is_staff=True)
        self.user = User.objects.create_user('club-split', 'split@example.com', first_name='Lejla', last_name='Begović')
        self.card = LoyaltyCard.objects.create(user=self.user, kod='519211', barkod='519211')
        near_user = User.objects.create_user('club-near', 'near@example.com', first_name='Adnan', last_name='Smajić')
        self.near = LoyaltyCard.objects.create(user=near_user, kod='519212', barkod='519212')

    def test_purchase_crossing_threshold_is_split_between_rates(self):
        from .moj_klub import calculate_club_stars
        self.assertEqual(calculate_club_stars(Decimal('100'), points_before=Decimal('250')), Decimal('125.00'))
        self.assertEqual(calculate_club_stars(Decimal('100'), points_before=Decimal('400')), Decimal('150.00'))
        self.assertEqual(calculate_club_stars(Decimal('120'), points_before=Decimal('0')), Decimal('120.00'))
        LoyaltyPurchase.objects.create(kartica=self.card, iznos=Decimal('250'))
        LoyaltyPurchase.objects.create(kartica=self.card, iznos=Decimal('100'))
        self.assertEqual(club_status(self.card)['stars'], Decimal('375.00'))

    def test_overview_matches_member_status_and_renders_for_staff(self):
        from .moj_klub import club_overview
        LoyaltyPurchase.objects.create(kartica=self.card, iznos=Decimal('350'))
        activate_club_reward(self.card, 5)
        LoyaltyPurchase.objects.create(kartica=self.near, iznos=Decimal('245'))

        overview = club_overview()
        self.assertEqual(overview['total'], 2)
        self.assertEqual(overview['plus_count'], 1)
        self.assertEqual(overview['stars_total'], club_status(self.card)['stars'] + club_status(self.near)['stars'])
        self.assertEqual([m['card'] for m in overview['near_plus']], [self.near])
        self.assertEqual(overview['spend_total'], Decimal('595'))

        self.client.force_login(self.staff)
        response = self.client.get(reverse('staff_loyalty_system'), {'tab': 'pregled'})
        self.assertContains(response, '★ Moj Klub Evidencija')
        self.assertContains(response, 'Blizu nivoa PLUS')
        self.assertContains(response, 'Adnan Smajić')
        self.assertContains(response, reverse('staff_loyalty_member', args=['519211']))
        self.assertContains(response, 'Aktiviran kupon 5% · Lejla Begović · −150 ★')

    def test_search_lives_in_evidencija_dialog_on_overview(self):
        self.client.force_login(self.staff)
        page = self.client.get(reverse('staff_loyalty_system'))
        self.assertEqual(page.context['desk_tab'], 'pregled')
        self.assertContains(page, 'data-evidencija-dialog')
        self.assertNotContains(page, 'data-autoopen')
        self.assertNotContains(page, '>Pretraga</a>')
        self.assertIsNotNone(page.context['club_overview'])

        old_link = self.client.get(reverse('staff_loyalty_system'), {'tab': 'pretraga'})
        self.assertEqual(old_link.context['desk_tab'], 'pregled')

        results = self.client.get(
            reverse('staff_loyalty_system'), {'q': 'Begović', 'mode': 'any', 'results': '1'},
            HTTP_X_LOYALTY_PARTIAL='1',
        )
        self.assertContains(results, 'data-autoopen')
        self.assertContains(results, reverse('staff_loyalty_member', args=['519211']))
        self.assertIsNone(results.context['club_overview'])

        LoyaltyPurchase.objects.create(kartica=self.card, iznos=Decimal('320'))
        results = self.client.get(
            reverse('staff_loyalty_system'), {'q': 'Begović', 'mode': 'any', 'results': '1'},
            HTTP_X_LOYALTY_PARTIAL='1',
        )
        card, = results.context['table_cards']
        self.assertTrue(card.club['plus'])
        self.assertEqual(card.club['stars'], Decimal('330.00'))  # 300 × 1 + 20 × 1,5
        self.assertContains(results, '★ PLUS')
        self.assertContains(results, '330,00 ★')
        self.assertNotContains(results, 'BRONZE')


    def test_viber_receipt_after_purchase_follows_moj_klub_rules(self):
        from .loyalty import loyalty_purchase_viber_message
        LoyaltyPurchase.objects.create(kartica=self.card, iznos=Decimal('250'))
        purchase = LoyaltyPurchase.objects.create(kartica=self.card, iznos=Decimal('100'))
        self.assertEqual(loyalty_purchase_viber_message(self.card, purchase)['message'], (
            '★ Moj Klub — CarpologijaBH\n'
            'Kupovina: 100,00 KM → +100 Nivo bodova · +125,00 ★\n'  # 50 × 1 + 50 × 1,5
            'Ukupno - 375,00 ★'
        ))
        activate_club_reward(self.card, 5)
        later = LoyaltyPurchase.objects.create(kartica=self.card, iznos=Decimal('50'))
        self.assertEqual(loyalty_purchase_viber_message(self.card, later)['message'], (
            '★ Moj Klub — CarpologijaBH\n'
            'Kupovina: 50,00 KM → +50 Nivo bodova · +75,00 ★\n'
            'Ukupno - 300,00 ★'  # 375 − 150 (kupon) + 75
        ))


class MojKlubTransitionTests(TestCase):
    """Prelazak sa loyalty: sve kupovine prije pokretanja = 1 ★ po 1 KM, poslije pokretanja novi obračun."""

    def test_all_previous_spend_becomes_stars_then_new_rules_apply(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo

        from .moj_klub import club_members
        tz = ZoneInfo('Europe/Sarajevo')
        user = User.objects.create_user('club-transition', 'transition@example.com')
        card = LoyaltyCard.objects.create(user=user, kod='519299', barkod='519299')
        old = LoyaltyPurchase.objects.create(kartica=card, iznos=Decimal('500'))
        first = LoyaltyPurchase.objects.create(kartica=card, iznos=Decimal('250'))
        second = LoyaltyPurchase.objects.create(kartica=card, iznos=Decimal('100'))
        order = Order.objects.create(
            korisnik=user, medjuzbir=Decimal('100'), ukupno=Decimal('105'),
            dostava=Decimal('5'), status=Order.Status.ZAVRSENA,
        )
        after = LoyaltyPurchase.objects.create(kartica=card, iznos=Decimal('100'))
        LoyaltyPurchase.objects.filter(pk=old.pk).update(kreirano=datetime(2025, 12, 20, tzinfo=tz))
        LoyaltyPurchase.objects.filter(pk=first.pk).update(kreirano=datetime(2026, 3, 1, tzinfo=tz))
        LoyaltyPurchase.objects.filter(pk=second.pk).update(kreirano=datetime(2026, 11, 2, tzinfo=tz))
        Order.objects.filter(pk=order.pk).update(
            kreirana=datetime(2026, 11, 10, tzinfo=tz), club_realized_at=datetime(2026, 11, 10, tzinfo=tz),
        )
        LoyaltyPurchase.objects.filter(pk=after.pk).update(kreirano=datetime(2026, 12, 5, tzinfo=tz))

        with self.settings(MOJ_KLUB_POCETAK=datetime(2026, 12, 1, tzinfo=tz)):
            status = club_status(card)
            # 500 (2025) + 250 + 100 + 100 = 950 ★ (1:1), pa 100 KM kao PLUS = 150 ★
            self.assertEqual(status['points'], Decimal('1050'))
            self.assertEqual(status['stars'], Decimal('1100.00'))
            self.assertTrue(status['plus'])
            self.assertEqual(club_members([card])[card.pk]['stars'], status['stars'])
            self.assertTrue(any('prenos kupovina' in entry['label'] for entry in status['history']))
            self.assertEqual(len(status['history']), 5)

    def test_migration_helper_makes_every_active_user_a_member(self):
        from importlib import import_module
        from django.apps import apps
        active = User.objects.create_user('club-registered', 'registered@example.com')
        inactive = User.objects.create_user('club-pending', 'pending@example.com', is_active=False)
        migration = import_module('EcommerceApp.migrations.0366_moj_klub_clanstvo_svim_korisnicima')
        migration.kartice_za_sve_korisnike(apps, None)
        self.assertTrue(LoyaltyCard.objects.filter(user=active).exists())
        self.assertFalse(LoyaltyCard.objects.filter(user=inactive).exists())


@override_settings(MOJ_KLUB_POCETAK=HISTORY_START, MOJ_KLUB_SAMO_SUPERUSERI=False, STORAGES={
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
})
class MojKlubSettingsTests(TestCase):
    def setUp(self):
        self.staff = User.objects.create_user('club-admin', 'admin@example.com', is_staff=True)
        self.user = User.objects.create_user('club-plus', 'plus@example.com')
        self.card = LoyaltyCard.objects.create(user=self.user, kod='519300', barkod='519300')
        self.url = reverse('staff_moj_klub_settings')

    def _settings_payload(self, **extra):
        data = {
            'action': 'postavke', 'prag_plus': '300', 'stopa_start': '1', 'stopa_plus': '1.5',
            'percent': ['5', '10', '15', '20'], 'cost': ['150', '250', '500', '1000'],
            'registracija_zvjezdice': '50', 'rodjendan_zvjezdice': '0',
        }
        data.update(extra)
        return data

    def test_admin_tabs_and_program_settings(self):
        self.client.force_login(self.staff)
        page = self.client.get(reverse('staff_loyalty_system'))
        for label in ('Pregled', 'Članovi', 'Dodjela', 'PLUS ponude', 'Postavke programa', 'Dnevnik', 'ADMINISTRACIJA'):
            self.assertContains(page, label)
        self.assertContains(self.client.get(reverse('staff_loyalty_system'), {'tab': 'postavke'}), 'Nivoi i skupljanje')
        response = self.client.post(self.url, self._settings_payload(
            percent=['5', '10', '', '25'], cost=['100', '200', '', '700'], rodjendan_zvjezdice='50',
        ))
        self.assertRedirects(response, reverse('staff_loyalty_system') + '?tab=postavke', fetch_redirect_response=False)
        LoyaltyPurchase.objects.create(kartica=self.card, iznos=Decimal('120'))
        status = club_status(self.card)
        self.assertEqual([(r['percent'], r['cost']) for r in status['rewards']], [(5, 100), (10, 200), (25, 700)])
        coupon = activate_club_reward(self.card, 5)
        self.assertEqual(coupon.club_stars_cost, 100)
        self.assertEqual(club_status(self.card)['stars'], Decimal('20.00'))
        with self.assertRaises(ValueError):
            activate_club_reward(self.card, 15)
        from .models import MojKlubPostavke
        self.assertEqual(MojKlubPostavke.load().rodjendan_zvjezdice, 50)
        log = self.client.get(reverse('staff_loyalty_system'), {'tab': 'dnevnik'})
        self.assertContains(log, 'Izmjena postavki: prag PLUS 300')
        self.assertContains(log, 'Aktiviran kupon 5%')

    def test_members_tab_and_star_grants(self):
        self.client.force_login(self.staff)
        LoyaltyPurchase.objects.create(kartica=self.card, iznos=Decimal('320'))
        other = LoyaltyCard.objects.create(user=User.objects.create_user('club-start', 's@example.com'), kod='519301', barkod='519301')
        page = self.client.get(reverse('staff_loyalty_system'), {'tab': 'clanovi', 'nivo': 'PLUS'})
        self.assertContains(page, '519300')
        self.assertNotContains(page, '519301')
        self.assertContains(page, reverse('staff_loyalty_member', args=['519300']))

        self.client.post(self.url, {'action': 'dodjela', 'aud': 'START', 'amount': '40', 'razlog': 'Promocija'})
        self.assertEqual(club_status(other)['stars'], Decimal('40.00'))
        self.assertEqual(club_status(self.card)['stars'], Decimal('330.00'))
        self.client.post(self.url, {'action': 'dodjela', 'aud': 'PLUS', 'amount': '30', 'razlog': 'PLUS bonus'})
        status = club_status(self.card)
        self.assertEqual(status['stars'], Decimal('360.00'))
        self.assertEqual(status['history'][0]['label'], 'PLUS bonus')
        self.assertEqual(status['points'], Decimal('320'))
        self.assertEqual(club_status(other)['stars'], Decimal('40.00'))
        for rejected in ({'aud': 'all'}, {'aud': 'one'}, {'aud': 'PLUS', 'smjer': 'oduzmi'}):
            response = self.client.post(self.url, {'action': 'dodjela', 'amount': '10', **rejected}, follow=True)
            self.assertEqual(response.status_code, 200)
        self.assertEqual(club_status(self.card)['stars'], Decimal('360.00'))
        self.assertEqual(club_status(other)['stars'], Decimal('40.00'))

    def test_plus_offer_only_for_plus_members_once_and_while_live(self):
        from .models import MojKlubPlusPonuda
        from .moj_klub import activate_plus_offer
        self.client.force_login(self.staff)
        until = (timezone.localdate() + timedelta(days=3)).isoformat()
        self.client.post(self.url, {
            'action': 'ponuda_nova', 'naziv': 'Zimska PLUS', 'postotak': '10', 'snizenje': '50',
            'vrijedi_do': until, 'aktivna': '1', 'clanovi': '',
        })
        offer = MojKlubPlusPonuda.objects.get()
        self.assertTrue(offer.u_toku)
        self.assertEqual((offer.postotak, offer.zvjezdice, offer.redovna_zvjezdice), (10, 125, 250))
        page = self.client.get(reverse('staff_loyalty_system'), {'tab': 'ponude'})
        self.assertContains(page, 'aktivna')
        self.assertContains(page, '250 → 125 ★')

        LoyaltyPurchase.objects.create(kartica=self.card, iznos=Decimal('100'))
        self.assertEqual(club_status(self.card)['offers'], [])  # START ne vidi ponude
        self.client.force_login(self.user)
        response = self.client.get(reverse('account'))
        self.assertContains(response, '<b>PLUS ponuda</b>')
        self.assertContains(response, '<span>Fali još</span><b class="hi">200 bodova</b>')
        self.assertNotContains(response, 'Zimska PLUS')
        self.assertNotContains(response, 'value="activate_plus_offer"')
        with self.assertRaisesMessage(ValueError, 'samo članovima nivoa PLUS'):
            activate_plus_offer(self.card, offer.pk)

        LoyaltyPurchase.objects.create(kartica=self.card, iznos=Decimal('300'))
        response = self.client.get(reverse('account'))
        self.assertContains(response, 'Zimska PLUS')
        response = self.client.post(reverse('account'), {'action': 'activate_plus_offer', 'offer': offer.pk}, follow=True)
        self.assertContains(response, 'PLUS ponuda je aktivirana')
        coupon = Coupon.objects.get(club_offer=offer)
        self.assertEqual((coupon.postotak, coupon.club_stars_cost), (10, 125))
        with self.assertRaisesMessage(ValueError, 'već iskoristili'):
            activate_plus_offer(self.card, offer.pk)

        self.client.force_login(self.staff)
        self.assertContains(self.client.get(reverse('staff_loyalty_system'), {'tab': 'ponude'}), 'value="ponuda_obrisi"')
        self.client.post(self.url, {'action': 'ponuda_obrisi', 'ponuda': offer.pk})
        self.assertFalse(MojKlubPlusPonuda.objects.filter(pk=offer.pk).exists())
        coupon.refresh_from_db()
        self.assertIsNone(coupon.club_offer_id)
        self.assertTrue(coupon.aktivan)
        self.assertEqual(coupon.club_stars_cost, 125)
        self.assertEqual(club_status(self.card)['offers'], [])

    def test_plus_free_shipping_offer_makes_delivery_free(self):
        from .models import MojKlubPlusPonuda
        from .pricing import izracunaj_sazetak
        self.client.force_login(self.staff)
        until = (timezone.localdate() + timedelta(days=3)).isoformat()
        self.client.post(self.url, {
            'action': 'ponuda_nova', 'vrsta': 'dostava', 'naziv': '', 'zvjezdice': '80',
            'redovna_zvjezdice': '160', 'vrijedi_do': until, 'aktivna': '1', 'clanovi': '',
        })
        offer = MojKlubPlusPonuda.objects.get()
        self.assertEqual((offer.vrsta, offer.naziv, offer.zvjezdice, offer.redovna_zvjezdice), ('dostava', 'Besplatna dostava', 80, 160))
        page = self.client.get(reverse('staff_loyalty_system'), {'tab': 'ponude'})
        self.assertContains(page, '+ Kupon za besplatnu dostavu')
        self.assertContains(page, 'Kupon za besplatnu dostavu: 160 → 80 ★')

        LoyaltyPurchase.objects.create(kartica=self.card, iznos=Decimal('400'))
        self.client.force_login(self.user)
        response = self.client.get(reverse('account'))
        self.assertContains(response, 'Besplatna dostava na jednu narudžbu')
        response = self.client.post(reverse('account'), {'action': 'activate_plus_offer', 'offer': offer.pk}, follow=True)
        self.assertContains(response, 'PLUS ponuda je aktivirana')
        coupon = Coupon.objects.get(club_offer=offer)
        self.assertEqual((coupon.vrsta, coupon.club_stars_cost), ('dostava', 80))
        self.assertEqual(club_status(self.card)['active'], [coupon])
        response = self.client.get(reverse('account'))
        self.assertContains(response, 'Kupljeno ✓')
        self.assertNotContains(response, f'club-offer-{offer.pk}"')
        from .moj_klub import activate_plus_offer
        with self.assertRaisesMessage(ValueError, 'već iskoristili'):
            activate_plus_offer(self.card, offer.pk)

        summary = izracunaj_sazetak(Decimal('50'), user=self.user, coupon_code=coupon.kod)
        self.assertEqual(summary['dostava'], Decimal('0.00'))
        self.assertEqual(summary['club_coupon_id'], coupon.pk)
        self.assertTrue(summary['kupon_primijenjen'])
        Coupon.objects.filter(pk=coupon.pk).update(aktivan=False)
        self.assertContains(self.client.get(reverse('account')), 'Iskorišteno ✓')
        self.client.force_login(self.staff)
        self.assertContains(self.client.get(reverse('staff_loyalty_system'), {'tab': 'ponude'}), 'value="ponuda_obrisi"')
        self.client.post(self.url, {'action': 'ponuda_obrisi', 'ponuda': offer.pk})
        self.assertFalse(MojKlubPlusPonuda.objects.filter(pk=offer.pk).exists())
        coupon.refresh_from_db()
        self.assertIsNone(coupon.club_offer_id)
        self.assertEqual(coupon.club_stars_cost, 80)

    def test_birthday_bonus_granted_once_per_year(self):
        from .models import MojKlubBonus, MojKlubPostavke
        settings = MojKlubPostavke.load()
        settings.rodjendan_zvjezdice = 40
        settings.save()
        self.client.force_login(self.user)
        today = timezone.localdate()
        self.client.post(reverse('account'), {'action': 'club_birthday', 'datum_rodjenja': today.replace(year=1990).isoformat()})
        self.card.refresh_from_db()
        self.assertEqual(self.card.datum_rodjenja.year, 1990)
        status = club_status(self.card)
        self.assertEqual(status['stars'], Decimal('40.00'))
        self.assertEqual(status['points'], 0)
        self.assertEqual(club_status(self.card)['stars'], Decimal('40.00'))
        self.assertEqual(MojKlubBonus.objects.count(), 1)
        # Kupac ne može sam promijeniti datum (da ne bi dobijao poklon više puta).
        self.client.post(reverse('account'), {'action': 'club_birthday', 'datum_rodjenja': '1991-01-01'})
        self.card.refresh_from_db()
        self.assertEqual(self.card.datum_rodjenja.year, 1990)


@override_settings(MOJ_KLUB_POCETAK=HISTORY_START, MOJ_KLUB_SAMO_SUPERUSERI=False, STORAGES={
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
})
class MojKlubAccountPageTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('club-page', 'page@example.com', first_name='Amra', last_name='Hodžić')
        self.card = LoyaltyCard.objects.create(user=self.user, kod='519400', barkod='519400')
        self.other = LoyaltyCard.objects.create(
            user=User.objects.create_user('club-other', 'other@example.com'), kod='519401', barkod='519401',
        )
        self.client.force_login(self.user)

    def test_status_card_and_new_sections_come_from_database(self):
        LoyaltyPurchase.objects.create(kartica=self.card, iznos=Decimal('120'))
        response = self.client.get(reverse('account'))
        self.assertContains(response, 'AMRA HODŽIĆ · 519400')
        self.assertContains(response, 'MOJ KLUB · ČLANSTVO')
        self.assertContains(response, '1 KM = 1 zvjezdica')
        self.assertContains(response, 'Još 180 nivo bodova do nivoa PLUS')
        self.assertContains(response, '120,00 ★')
        self.assertContains(response, '519400')
        for title in ('Utroši zvjezdice', 'Vaše pogodnosti', 'Nivoi programa', 'Uporedi nivoe', 'Istorija zvjezdica', 'Početak je vrlo jednostavan', 'Moje narudžbe', 'Nivo bodova'):
            self.assertContains(response, title)
        self.assertContains(response, 'Nemate aktivnih kupona.')
        self.assertContains(response, '<td class="sm">PREKO 250 KM</td><td class="sm top">PREKO 200 KM</td>')

        from .models import MojKlubPostavke
        settings = MojKlubPostavke.load()
        settings.prag_plus, settings.stopa_plus = Decimal('100'), Decimal('2')
        settings.save()
        LoyaltyPurchase.objects.create(kartica=self.card, iznos=Decimal('10'))
        status = club_status(self.card)
        self.assertTrue(status['plus'])
        # 100 × 1 + 20 × 2 (do praga START, ostatak PLUS) + 10 × 2
        self.assertEqual(status['stars'], Decimal('160.00'))
        self.assertContains(self.client.get(reverse('account')), '1 KM = 2 zvjezdice')

    def test_plus_sees_only_assigned_or_general_offers_with_regular_price(self):
        from .models import MojKlubPlusPonuda
        LoyaltyPurchase.objects.create(kartica=self.card, iznos=Decimal('400'))
        LoyaltyPurchase.objects.create(kartica=self.other, iznos=Decimal('400'))
        general = MojKlubPlusPonuda.objects.create(naziv='Za sve PLUS', postotak=10, zvjezdice=125, trajanje_dana=5)
        mine = MojKlubPlusPonuda.objects.create(naziv='Samo moja', postotak=15, zvjezdice=200, trajanje_dana=5)
        mine.clanovi.set([self.card])
        theirs = MojKlubPlusPonuda.objects.create(naziv='Tuđa ponuda', postotak=20, zvjezdice=300, trajanje_dana=5)
        theirs.clanovi.set([self.other])

        response = self.client.get(reverse('account'))
        self.assertContains(response, 'Za sve PLUS')
        self.assertContains(response, 'Samo moja')
        self.assertNotContains(response, 'Tuđa ponuda')
        self.assertContains(response, ' 250</s>')
        self.assertContains(response, '<em class="dsc">-50%</em>')
        from .moj_klub import activate_plus_offer
        with self.assertRaisesMessage(ValueError, 'više nije dostupna'):
            activate_plus_offer(self.card, theirs.pk)
        activate_plus_offer(self.card, general.pk)
        response = self.client.get(reverse('account'))
        self.assertContains(response, 'Kupljeno ✓')
        self.assertContains(response, 'Aktivni kuponi <span class="cnt">1</span>', html=False)

    def test_club_rewards_only_in_cart_not_checkout(self):
        product = Product.objects.create(naziv='Artikal checkout klub', cijena=Decimal('40'), stanje=5, na_stanju=True)
        LoyaltyPurchase.objects.create(kartica=self.card, iznos=Decimal('200'))
        coupon = activate_club_reward(self.card, 5)
        self.client.post(reverse('add_to_cart', args=[product.slug]), {'quantity': 1})
        self.client.post(reverse('apply_coupon'), {'kod': coupon.kod, 'next': 'checkout'})
        response = self.client.get(reverse('checkout'))
        self.assertNotContains(response, 'Primijeni popust / Utroši zvjezdice')
        self.assertNotContains(response, 'club-cart-rewards')
        response = self.client.get(reverse('cart'))
        self.assertContains(response, '★ Primijeni popust / Utroši zvjezdice')
        response = self.client.post(reverse('remove_coupon'), {'next': 'checkout'})
        self.assertRedirects(response, reverse('checkout'), fetch_redirect_response=False)


@override_settings(MOJ_KLUB_POCETAK=HISTORY_START, MOJ_KLUB_SAMO_SUPERUSERI=True, STORAGES={
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
})
class MojKlubSuperuserOnlyTests(TestCase):
    def test_regular_customer_does_not_see_or_use_club(self):
        user = User.objects.create_user('club-hidden', 'hidden@example.com')
        LoyaltyCard.objects.create(user=user, kod='519450', barkod='519450')
        self.client.force_login(user)
        response = self.client.get(reverse('account'))
        self.assertNotContains(response, 'MOJ KLUB · ČLANSTVO')
        self.assertNotContains(response, 'Utroši zvjezdice')
        self.assertContains(response, '<title>Moj nalog')
        response = self.client.post(reverse('account'), {'action': 'activate_club_reward', 'percent': '5'}, follow=True)
        self.assertContains(response, 'Moj Klub trenutno nije dostupan.')
        self.assertFalse(Coupon.objects.filter(vlasnik=user, club_stars_cost__gt=0).exists())

    def test_superuser_sees_club(self):
        user = User.objects.create_superuser('club-admin', 'admin@example.com', 'x')
        LoyaltyCard.objects.create(user=user, kod='519451', barkod='519451')
        self.client.force_login(user)
        self.assertContains(self.client.get(reverse('account')), 'MOJ KLUB · ČLANSTVO')


@override_settings(MOJ_KLUB_POCETAK=HISTORY_START, MOJ_KLUB_SAMO_SUPERUSERI=False, STORAGES={
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
})
class MojKlubMemberPopupTests(TestCase):
    def setUp(self):
        self.staff = User.objects.create_user('club-popup-staff', 'ps@example.com', is_staff=True)
        self.user = User.objects.create_user('club-popup', 'pop@example.com', first_name='Emir', last_name='Kovač')
        self.card = LoyaltyCard.objects.create(user=self.user, kod='519500', barkod='519500')
        LoyaltyPurchase.objects.create(kartica=self.card, iznos=Decimal('120'))
        self.client.force_login(self.staff)
        self.url = reverse('staff_loyalty_member', args=['519500']) + '?popup=1&pogled=clan'

    def test_evidencija_shows_active_coupons_and_redeems_them(self):
        coupon = Coupon.objects.create(
            vlasnik=self.user, kod='KLUB-RADNJA1', naziv='Moj Klub · 10% popusta', postotak=10, club_stars_cost=100,
        )
        url = reverse('staff_loyalty_member', args=['519500']) + '?popup=1'
        page = self.client.get(url)
        self.assertContains(page, 'Aktivirani kuponi kupca (1)')
        self.assertContains(page, 'name="kupon" value="%d"' % coupon.pk)
        self.assertContains(page, 'Iskoristi')

        page = self.client.post(url, {'action': 'mk_iskoristi_kupon', 'kupon': coupon.pk}, follow=True)
        self.assertContains(page, 'Kupon 10% je iskorišten i uklonjen kupcu.')
        self.assertContains(page, 'Kupac nema aktiviranih kupona.')
        coupon.refresh_from_db()
        self.assertFalse(coupon.aktivan)
        self.assertEqual(club_status(self.card)['active'], [])

        page = self.client.post(url, {'action': 'mk_iskoristi_kupon', 'kupon': coupon.pk}, follow=True)
        self.assertContains(page, 'Kupon više nije aktivan.')

    def test_members_popup_layout_and_actions(self):
        page = self.client.get(self.url)
        for text in ('Emir Kovač', 'Kartica 519500', 'Do nivoa PLUS', '180 bodova', 'Lični podaci',
                     'Ručna korekcija zvjezdica', 'Historija zvjezdica', 'Obriši člana',
                     'tab=dodjela&amp;vrsta=po', 'q=Emir%20Kova%C4%8D'):
            self.assertContains(page, text)
        self.assertNotContains(page, 'Evidentiranje kupovine')
        self.assertNotContains(page, 'Sačuvaj bodove')
        # Evidencija i dalje koristi stari prozor.
        self.assertContains(self.client.get(reverse('staff_loyalty_member', args=['519500']) + '?popup=1'), 'Evidentiranje kupovine')

        response = self.client.post(self.url, {
            'action': 'mk_licni_podaci', 'ime_prezime': 'Emir Kovačević', 'email': 'emir@example.com',
            'telefon': '061222333', 'datum_rodjenja': '1990-05-04', 'adresa': 'Titova 1', 'grad': 'Sarajevo', 'postanski_broj': '71000',
        }, follow=True)
        self.assertContains(response, 'Lični podaci su sačuvani.')
        self.user.refresh_from_db()
        self.card.refresh_from_db()
        self.assertEqual((self.user.last_name, self.user.email, self.user.profil.grad), ('Kovačević', 'emir@example.com', 'Sarajevo'))
        self.assertEqual(str(self.card.datum_rodjenja), '1990-05-04')

        self.client.post(self.url, {'action': 'mk_nivo_bodovi', 'nivo_bodovi': '310'})
        status = club_status(self.card)
        self.assertEqual(status['points'], Decimal('310'))
        self.assertTrue(status['plus'])
        self.assertEqual(status['stars'], Decimal('120.00'))

        self.client.post(self.url, {'action': 'mk_zvjezdice', 'zvjezdice': '20', 'razlog': 'Bonus', 'smjer': 'dodaj'})
        response = self.client.post(self.url, {'action': 'mk_zvjezdice', 'zvjezdice': '500', 'smjer': 'oduzmi'}, follow=True)
        self.assertContains(response, 'nema dovoljno zvjezdica')
        self.assertEqual(club_status(self.card)['stars'], Decimal('140.00'))

        response = self.client.post(self.url, {'action': 'mk_obrisi'}, follow=True)
        self.assertContains(response, 'uklonjen iz Moj Kluba')
        self.user.refresh_from_db()
        self.assertFalse(self.user.is_active)

    def test_grant_tab_only_shows_and_accepts_star_grants(self):
        from .models import MojKlubPlusPonuda

        settings_url = reverse('staff_moj_klub_settings')
        page = self.client.get(reverse('staff_loyalty_system'), {'tab': 'dodjela', 'vrsta': 'po', 'clan': '519500'})
        self.assertContains(page, 'Samo START članovi')
        self.assertContains(page, 'Samo PLUS članovi')
        self.assertContains(page, '<option value="stars">Zvjezdice</option>')
        self.assertNotContains(page, 'name="kartica"')
        self.assertNotContains(page, 'value="po"')
        self.assertNotContains(page, 'Nedavne dodjele')
        response = self.client.post(settings_url, {'action': 'dodjela', 'vrsta': 'po', 'aud': 'PLUS'}, follow=True)
        self.assertContains(response, 'Na ovom obrascu možete samo dodijeliti zvjezdice.')
        self.assertFalse(MojKlubPlusPonuda.objects.exists())


@override_settings(STORAGES={
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
})
class UniquePhoneAndEmailTests(TestCase):
    def test_registration_rejects_phone_and_email_already_used_anywhere(self):
        from .forms import ProfileForm, RegisterForm
        from .models import UserProfile
        store = User.objects.create_user('loy_radnja', 'radnja@example.com')
        UserProfile.objects.create(user=store, telefon='061 222 333')
        site = User.objects.create_user('site@example.com', 'site@example.com')
        UserProfile.objects.create(user=site, telefon='+38762111222')

        def errors(**data):
            form = RegisterForm(data={
                'ime_prezime': 'Novi Kupac', 'email': 'novi@example.com', 'telefon': '',
                'lozinka': 'tajna1234', 'lozinka_potvrda': 'tajna1234', **data,
            })
            form.is_valid()
            return form.errors

        self.assertIn('telefon', errors(telefon='061222333'))   # broj s kartice iz radnje
        self.assertIn('telefon', errors(telefon='062111222'))   # broj drugog naloga (+387 format)
        self.assertIn('email', errors(email='RADNJA@example.com'))
        self.assertNotIn('telefon', errors(telefon='063444555'))
        profile = ProfileForm(data={'ime_prezime': 'Site', 'email': 'site@example.com', 'telefon': '061222333'}, exclude_user_id=site.pk)
        profile.is_valid()
        self.assertIn('telefon', profile.errors)
