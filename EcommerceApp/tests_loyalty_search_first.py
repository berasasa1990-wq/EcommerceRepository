from datetime import datetime, timezone as dt_timezone
from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse
from .models import LoyaltyCard


@override_settings(SITE_PREP_ENABLED=False, MOJ_KLUB_POCETAK=datetime(2026, 1, 1, tzinfo=dt_timezone.utc), STORAGES={
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
})
class LoyaltySearchFirstTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser('desk-admin', 'desk@example.com', 'password')
        self.client.force_login(self.admin)

    def test_initial_page_has_search_without_member_list(self):
        response = self.client.get(reverse('staff_loyalty_system'))
        self.assertContains(response, 'Pronađite Moj Klub člana')
        self.assertContains(response, 'id="loyOfflineQ"')
        self.assertNotContains(response, '<div class="loy-table">')
        self.assertNotContains(response, 'id="loyLedger"')
        self.assertEqual(response.context['table_cards'], [])

    def test_issue_tab_is_gone_because_registration_creates_membership(self):
        for params in ({'tab': 'novi'}, {'novi': '1'}):
            response = self.client.get(reverse('staff_loyalty_system'), params)
            self.assertEqual(response.context['desk_tab'], 'pregled')
            self.assertNotContains(response, 'Izdavanje kartice')
            self.assertNotContains(response, 'id="loyNewForm"')

    def test_unique_search_opens_member(self):
        user = User.objects.create_user('unique-member', first_name='Jedinstveni', last_name='Kupac')
        card = LoyaltyCard.objects.create(user=user, kod='482913')
        response = self.client.get(reverse('staff_loyalty_system'), {'q': 'Jedinstveni', 'mode': 'any'})
        self.assertEqual(response.status_code, 302)
        from .loyalty import loyalty_member_url
        self.assertEqual(response.url, loyalty_member_url(card.kod))
        detail = self.client.get(response.url)
        self.assertEqual(detail.status_code, 200)
        self.assertContains(detail, 'loyalty-site-theme.css')

    def test_empty_search_results_do_not_show_other_members(self):
        response = self.client.get(reverse('staff_loyalty_system'), {'q': 'nema-ovog-kupca', 'mode': 'any'})
        self.assertContains(response, 'Nema rezultata.')
        self.assertEqual(response.context['table_cards'], [])

    def test_duplicate_phone_is_rejected_with_popup_error(self):
        from .loyalty import izdaj_loyalty_karticu
        card, user = izdaj_loyalty_karticu('Postojeci', 'Clan', '061234567')
        users_before = User.objects.count()
        cards_before = LoyaltyCard.objects.count()
        response = self.client.post(reverse('staff_loyalty_system'), {
            'action': 'open_card', 'channel': 'admin', 'ime': 'Novi',
            'prezime': 'Clan', 'telefon': '061234567',
        }, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.status_code, 409)
        self.assertIn('već registrovan', response.json()['error'])
        self.assertEqual(User.objects.count(), users_before)
        self.assertEqual(LoyaltyCard.objects.count(), cards_before)
        user.refresh_from_db()
        self.assertEqual(user.first_name, 'Postojeci')

    def test_purchase_opens_viber_draft_with_updated_balance_once(self):
        from .loyalty import izdaj_loyalty_karticu, loyalty_member_url
        from urllib.parse import parse_qs, urlparse
        card, user = izdaj_loyalty_karticu('Test', 'Kupac', '061234567')
        url = loyalty_member_url(card.kod)
        response = self.client.post(url, {'action': 'evidentiraj_kupovinu', 'iznos': '125.50', 'placanje': 'gotovina'})
        self.assertEqual(response.status_code, 302)
        page = self.client.get(response.url)
        self.assertContains(page, 'id="purchaseViberDialog"')
        self.assertNotContains(page, 'Kopiraj poruku i otvori Viber')
        receipt = page.context['purchase_viber']
        expected = (
            '★ Moj Klub — CarpologijaBH\n'
            'Kupovina: 125,50 KM → +125,50 Nivo bodova · +125,50 ★\n'
            'Ukupno - 125,50 ★'
        )
        self.assertEqual(receipt['message'], expected)
        parsed = parse_qs(urlparse(receipt['url']).query)
        self.assertEqual(parsed['number'], ['+38761234567'])
        self.assertEqual(parsed['draft'], [expected])
        self.assertIn('%20', receipt['url'])
        self.assertIn('%0A', receipt['url'])
        self.assertNotContains(self.client.get(url), 'id="purchaseViberDialog"')

    def test_member_can_reset_points_without_erasing_purchase_history(self):
        from decimal import Decimal

        from django.contrib.admin.models import LogEntry

        from .loyalty import azuriraj_loyalty_nakon_narudzbe, commit_loyalty_purchase
        from .models import Coupon, LoyaltyPurchase, Order

        staff = User.objects.create_user('loyalty-staff', is_staff=True)
        self.client.force_login(staff)
        user = User.objects.create_user('reset-member', email='reset@example.com')
        card = LoyaltyCard.objects.create(user=user, kod='519234', barkod='519234')
        order = Order.objects.create(
            broj='519234', korisnik=user, email=user.email, ukupno=Decimal('200.00'),
        )
        old_purchase = commit_loyalty_purchase(card, '400')
        self.assertEqual(card.nivo, LoyaltyCard.Nivo.SREBRNA)

        url = reverse('staff_loyalty_member', kwargs={'kod': card.kod})
        self.assertContains(self.client.get(url), 'Resetuj poene')
        self.assertContains(self.client.get(f'{url}?popup=1'), 'Resetuj poene')
        card.refresh_from_db()
        self.assertEqual(card.ukupna_potrosnja, Decimal('600.00'))

        for password in ('', 'pogresna'):
            response = self.client.post(f'{url}?popup=1', {
                'action': 'resetuj_poene', 'reset_password': password,
            }, follow=True)
            self.assertContains(response, 'Lozinka za resetovanje poena nije ispravna.')
            card.refresh_from_db()
            self.assertEqual(card.ukupna_potrosnja, Decimal('600.00'))
            self.assertIsNone(card.poeni_resetovani_at)

        response = self.client.post(f'{url}?popup=1', {
            'action': 'resetuj_poene', 'reset_password': 'admin',
        }, follow=True)
        self.assertContains(response, 'Poeni su resetovani na 0.')
        card.refresh_from_db()
        self.assertEqual(card.ukupna_potrosnja, 0)
        self.assertEqual(card.nivo, LoyaltyCard.Nivo.BRONZA)
        self.assertEqual(Coupon.objects.get(loyalty_kartica=card).postotak, 3)
        self.assertTrue(LogEntry.objects.filter(user=staff, object_id=str(card.pk)).exists())

        commit_loyalty_purchase(card, '25.50')
        self.assertEqual(card.ukupna_potrosnja, Decimal('25.50'))
        new_order = Order.objects.create(
            broj='519235', korisnik=user, email=user.email, ukupno=Decimal('10.00'),
        )
        azuriraj_loyalty_nakon_narudzbe(new_order)
        card.refresh_from_db()
        self.assertEqual(card.ukupna_potrosnja, Decimal('35.50'))
        self.assertTrue(LoyaltyPurchase.objects.filter(pk=old_purchase.pk).exists())
        self.assertTrue(Order.objects.filter(pk=order.pk).exists())

    def test_invalid_purchase_does_not_offer_viber(self):
        from .loyalty import izdaj_loyalty_karticu, loyalty_member_url
        card, user = izdaj_loyalty_karticu('Test', 'Kupac', '061234567')
        response = self.client.post(loyalty_member_url(card.kod), {'action': 'evidentiraj_kupovinu', 'iznos': '-10'}, follow=True)
        self.assertNotContains(response, 'id="purchaseViberDialog"')

    def test_live_search_returns_clickable_member_even_for_unique_match(self):
        user = User.objects.create_user('lookup-popup', first_name='Amra', last_name='Dedić')
        card = LoyaltyCard.objects.create(user=user, kod='482913')
        for query in ('4829 13', 'AmraDedić', '  AMRA   Dedić  '):
            response = self.client.get(reverse('staff_loyalty_system'), {'q': query, 'mode': 'any', 'results': '1'})
            self.assertContains(response, 'data-open-profile')
            self.assertContains(response, 'class="ld-code">482913</span>')
            self.assertEqual([item.pk for item in response.context['table_cards']], [card.pk])

    def test_popup_records_decimal_comma_and_ledger_totals_follow_filter(self):
        from .loyalty import izdaj_loyalty_karticu, loyalty_member_url

        card, _ = izdaj_loyalty_karticu('Test', 'Kupac', '061234567')
        other, _ = izdaj_loyalty_karticu('Drugi', 'Kupac', '061234568')
        popup = loyalty_member_url(card.kod) + '?popup=1'
        invalid = self.client.post(popup, {'action': 'evidentiraj_kupovinu', 'iznos': '0'}, follow=True)
        self.assertContains(invalid, 'Unesite ispravan iznos.')
        response = self.client.post(popup, {'action': 'evidentiraj_kupovinu', 'iznos': '84,90'}, follow=True)
        self.assertContains(response, 'Kupovina evidentirana: 84,90 KM · +84,90 Nivo bodova · +84,90 ★')
        self.assertContains(response, 'data-purchase-viber')
        self.assertNotContains(response, 'Kopiraj cijelu poruku')
        self.assertContains(response, '★ Moj Klub — CarpologijaBH')
        self.assertContains(response, 'Kupovina: 84,90 KM → +84,90 Nivo bodova · +84,90 ★')
        self.assertContains(response, 'Ukupno - 84,90 ★')
        self.assertContains(response, 'Istorija zvjezdica')
        self.assertContains(response, 'data-club-preview')
        self.client.post(loyalty_member_url(other.kod), {'action': 'evidentiraj_kupovinu', 'iznos': '20'})
        url = reverse('staff_loyalty_system')
        ledger = self.client.get(url, {'tab': 'kupovine'})
        self.assertEqual(ledger.context['desk_ledger']['displayed_total'], '104,90')
        display_code = f'{card.kod[:4]} {card.kod[4:]}'
        filtered = self.client.get(url, {'tab': 'kupovine', 'kartica': display_code})
        self.assertEqual(filtered.context['desk_ledger']['displayed_count'], 1)
        self.assertEqual(filtered.context['desk_ledger']['displayed_total'], '84,90')

    def test_open_card_backend_creates_card_with_full_name_and_email(self):
        url = reverse('staff_loyalty_system')
        response = self.client.post(url, {
            'action': 'open_card', 'channel': 'admin', 'ime_prezime': 'Amra Dedić',
            'telefon': '061234567', 'email': 'amra@example.com',
        }, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.status_code, 200, response.content)
        card = LoyaltyCard.objects.get(user__email='amra@example.com')
        self.assertEqual(card.user.get_full_name(), 'Amra Dedić')
        self.assertEqual(card.nivo, LoyaltyCard.Nivo.BRONZA)
        preview = self.client.get(response.json()['redirect'], {'popup': '1'})
        self.assertContains(preview, 'data-issued-card')


class AccountLoyaltyBarcodeTests(TestCase):
    def test_signed_in_customer_receives_barcode_of_own_card_number(self):
        from .loyalty import generisi_loyalty_barcode_png

        user = User.objects.create_user('barcode-member')
        LoyaltyCard.objects.create(user=user, kod='482913', barkod='913482')
        url = reverse('account_loyalty_barcode')

        self.assertEqual(self.client.get(url).status_code, 302)
        self.client.force_login(user)
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'image/png')
        self.assertIn('no-store', response['Cache-Control'])
        self.assertEqual(response.content, generisi_loyalty_barcode_png('482913', for_screen=True, code39=True))
        self.assertEqual(self.client.get(url, {'card_id': '999'}).content, response.content)
