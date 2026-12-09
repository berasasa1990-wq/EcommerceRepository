import re
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth.models import User
from django.contrib.auth.tokens import default_token_generator
from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

from .account_verification import verification_token_generator
from .models import UserProfile


@override_settings(TURNSTILE_SITE_KEY='', TURNSTILE_SECRET_KEY='', SITE_PREP_ENABLED=False,
    SECURE_SSL_REDIRECT=False, EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend', STORAGES={
        'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
        'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
    })
class EmailVerificationTests(TestCase):
    def setUp(self):
        self.payload = {'ime_prezime': 'Novi Kupac', 'email': 'verify@example.com',
                        'lozinka': 'Password-123!', 'lozinka_potvrda': 'Password-123!'}

    def register(self):
        response = self.client.post(reverse('register'), self.payload)
        self.assertRedirects(response, reverse('login'), fetch_redirect_response=False)
        self.user = User.objects.get(username=self.payload['email'])
        return re.search(r'https?://\S+', mail.outbox[-1].body).group(0)

    def test_email_link_activates_and_logs_in_immediately(self):
        link = self.register()
        self.assertEqual(mail.outbox[-1].to, [self.payload['email']])
        self.assertFalse(self.user.is_active)
        self.assertNotIn('_auth_user_id', self.client.session)
        # Klik na link: nalog trajno potvrđen i aktivan, kupac ide na prijavu (email upisan).
        response = self.client.get(link)
        self.assertRedirects(response, reverse('login') + '?email=verify%40example.com', fetch_redirect_response=False)
        self.user.refresh_from_db()
        self.assertTrue(self.user.is_active)
        self.assertNotIn('_auth_user_id', self.client.session)
        self.assertContains(self.client.get(reverse('login') + '?email=verify%40example.com'), 'value="verify@example.com"')
        # Prijava emailom i lozinkom radi — i kasnije, uvijek.
        self.assertEqual(self.client.post(reverse('login'), self.payload).status_code, 302)
        self.assertEqual(int(self.client.session['_auth_user_id']), self.user.pk)
        self.client.logout()
        self.assertEqual(self.client.post(reverse('login'), self.payload).status_code, 302)
        # Ponovni klik na isti link ne pravi grešku: prijavljen kupac ide na nalog.
        self.assertRedirects(self.client.get(link), reverse('account'), fetch_redirect_response=False)
        # A previously consumed link cannot reactivate a later disabled account.
        self.client.logout()
        self.user.is_active = False
        self.user.save(update_fields=['is_active'])
        self.assertRedirects(self.client.get(link), reverse('register'), fetch_redirect_response=False)
        self.user.refresh_from_db()
        self.assertFalse(self.user.is_active)

    def test_link_works_in_another_browser_or_device(self):
        link = self.register()
        other_browser = self.client_class()
        response = other_browser.get(link)
        self.assertRedirects(response, reverse('login') + '?email=verify%40example.com', fetch_redirect_response=False)
        self.user.refresh_from_db()
        self.assertTrue(self.user.is_active)
        # Prijava radi u bilo kojem pregledniku (i onom u kojem je rađena registracija).
        self.assertEqual(other_browser.post(reverse('login'), self.payload).status_code, 302)
        self.assertEqual(self.client.post(reverse('login'), self.payload).status_code, 302)

    def test_login_before_confirmation_resends_link_instead_of_wrong_password(self):
        self.register()
        sent = len(mail.outbox)
        response = self.client.post(reverse('login'), self.payload)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'još nije potvrđen')
        self.assertNotContains(response, 'Pogrešan email ili lozinka')
        self.assertEqual(len(mail.outbox), sent + 1)
        self.assertNotIn('_auth_user_id', self.client.session)
        # Novi link radi i prijavljuje kupca.
        new_link = re.search(r'https?://\S+', mail.outbox[-1].body).group(0)
        self.assertRedirects(self.client.get(new_link), reverse('login') + '?email=verify%40example.com', fetch_redirect_response=False)
        self.assertEqual(self.client.post(reverse('login'), self.payload).status_code, 302)

    def test_wrong_password_for_unverified_account_sends_nothing(self):
        self.register()
        sent = len(mail.outbox)
        response = self.client.post(reverse('login'), dict(self.payload, lozinka='Wrong-123!'))
        self.assertContains(response, 'Pogrešan email ili lozinka')
        self.assertEqual(len(mail.outbox), sent)

    def test_registering_again_with_unconfirmed_email_sends_new_link(self):
        self.register()
        first_pk = self.user.pk
        payload = dict(self.payload, lozinka='Novo-Geslo-456!', lozinka_potvrda='Novo-Geslo-456!', ime_prezime='Novo Ime')
        response = self.client.post(reverse('register'), payload)
        self.assertRedirects(response, reverse('login'), fetch_redirect_response=False)
        self.assertEqual(User.objects.filter(email__iexact=self.payload['email']).count(), 1)
        user = User.objects.get(pk=first_pk)
        self.assertTrue(user.check_password('Novo-Geslo-456!'))
        self.assertEqual(user.first_name, 'Novo Ime')
        link = re.search(r'https?://\S+', mail.outbox[-1].body).group(0)
        self.client.get(link)
        self.assertEqual(self.client.post(reverse('login'), dict(self.payload, lozinka='Novo-Geslo-456!')).status_code, 302)

    def test_registering_again_with_confirmed_email_is_rejected(self):
        link = self.register()
        self.client.get(link)
        response = self.client.post(reverse('register'), self.payload)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'već postoji')

    def test_password_reset_confirms_unverified_account(self):
        self.register()
        response = self.client.post(reverse('password_reset'), {'email': self.payload['email']})
        self.assertEqual(response.status_code, 302)
        reset_link = re.search(r'https?://\S+/lozinka/potvrdi/\S+', mail.outbox[-1].body).group(0)
        response = self.client.get(reset_link, follow=True)
        set_url = response.redirect_chain[-1][0]
        response = self.client.post(set_url, {'new_password1': 'Reset-Geslo-789!', 'new_password2': 'Reset-Geslo-789!'})
        self.assertEqual(response.status_code, 302)
        self.user.refresh_from_db()
        self.assertTrue(self.user.is_active)
        login = self.client.post(reverse('login'), dict(self.payload, lozinka='Reset-Geslo-789!'))
        self.assertEqual(login.status_code, 302)

    def test_moj_klub_membership_starts_only_after_email_confirmation(self):
        from .models import LoyaltyCard
        link = self.register()
        self.assertFalse(LoyaltyCard.objects.filter(user=self.user).exists())
        response = self.client.get(link, follow=True)
        self.assertContains(response, 'dobrodošli u Moj Klub! Na poklon ste dobili 50 ★.')
        self.assertTrue(LoyaltyCard.objects.filter(user=self.user).exists())
        from .moj_klub import club_status
        status = club_status(LoyaltyCard.objects.get(user=self.user))
        self.assertEqual(status['stars'], 50)
        self.assertEqual(status['points'], 0)
        self.assertEqual(status['history'][0]['label'], 'Poklon za učlanjenje')
        # Ponovni klik na link ne pravi drugu karticu ni drugi poklon.
        self.client.get(link)
        self.assertEqual(LoyaltyCard.objects.filter(user=self.user).count(), 1)
        self.assertEqual(club_status(LoyaltyCard.objects.get(user=self.user))['stars'], 50)

    def test_invalid_expired_and_password_reset_tokens_cannot_activate(self):
        self.register()
        uid = urlsafe_base64_encode(force_bytes(self.user.pk))
        reset_token = default_token_generator.make_token(self.user)
        with patch.object(verification_token_generator, '_now', return_value=timezone.now().replace(tzinfo=None) - timedelta(days=4)):
            expired = verification_token_generator.make_token(self.user)
        for token in ('invalid-token', reset_token, expired):
            # Nepotvrđen nalog: vodi na prijavu, gdje se šalje novi link.
            self.assertRedirects(self.client.get(reverse('activate', args=[uid, token])),
                                 reverse('login') + '?email=verify%40example.com', fetch_redirect_response=False)
            self.user.refresh_from_db()
            self.assertFalse(self.user.is_active)
            self.assertNotIn('_auth_user_id', self.client.session)

    def test_cloudflare_is_required_even_when_unreachable(self):
        import requests
        User.objects.create_user('existing', email=self.payload['email'], password=self.payload['lozinka'])
        with override_settings(TURNSTILE_SITE_KEY='site', TURNSTILE_SECRET_KEY='secret'), \
                patch('EcommerceApp.views.requests.post', side_effect=requests.ConnectionError('down')):
            response = self.client.post(reverse('login'), dict(self.payload, cf_turnstile_response='tok'))
        self.assertEqual(response.status_code, 200)
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_cloudflare_success_logs_in_and_pages_wait_for_it(self):
        user = User.objects.create_user('existing', email=self.payload['email'], password=self.payload['lozinka'])
        ok = type('R', (), {'json': lambda self: {'success': True}})()
        with override_settings(TURNSTILE_SITE_KEY='site', TURNSTILE_SECRET_KEY='secret'):
            for name in ('login', 'register'):
                page = self.client.get(reverse(name))
                self.assertContains(page, 'data-turnstile-submit')
                self.assertContains(page, 'data-callback="mkTurnstileOk"')
            with patch('EcommerceApp.views.requests.post', return_value=ok):
                response = self.client.post(reverse('login'), dict(self.payload, cf_turnstile_response='tok'))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(int(self.client.session['_auth_user_id']), user.pk)

    def test_unverified_login_resends_link_only_after_cloudflare_passes(self):
        self.register()
        sent = len(mail.outbox)
        bad = type('R', (), {'json': lambda self: {'success': False}})()
        with override_settings(TURNSTILE_SITE_KEY='site', TURNSTILE_SECRET_KEY='secret'), \
                patch('EcommerceApp.views.requests.post', return_value=bad):
            response = self.client.post(reverse('login'), dict(self.payload, cf_turnstile_response='tok'))
        self.assertContains(response, 'Cloudflare provjera')
        self.assertEqual(len(mail.outbox), sent)

    def test_turnstile_rejection_still_blocks(self):
        User.objects.create_user('existing', email=self.payload['email'], password=self.payload['lozinka'])
        fake = type('R', (), {'json': lambda self: {'success': False}})()
        with override_settings(TURNSTILE_SITE_KEY='site', TURNSTILE_SECRET_KEY='secret'), \
                patch('EcommerceApp.views.requests.post', return_value=fake):
            response = self.client.post(reverse('login'), dict(self.payload, cf_turnstile_response='tok'))
        self.assertEqual(response.status_code, 200)
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_smtp_failure_rolls_back_account_and_does_not_log_in(self):
        with patch('EcommerceApp.account_verification.send_mail', side_effect=RuntimeError('SMTP failed')):
            response = self.client.post(reverse('register'), self.payload)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Email za potvrdu nije poslan.')
        self.assertFalse(User.objects.filter(email=self.payload['email']).exists())
        self.assertFalse(UserProfile.objects.filter(user__email=self.payload['email']).exists())
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_existing_active_accounts_keep_login_access(self):
        user = User.objects.create_user('existing', email=self.payload['email'], password=self.payload['lozinka'])
        response = self.client.post(reverse('login'), self.payload)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(int(self.client.session['_auth_user_id']), user.pk)
