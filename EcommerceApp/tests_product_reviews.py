from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import Product, ProductReview


@override_settings(TURNSTILE_SITE_KEY='', TURNSTILE_SECRET_KEY='', SITE_PREP_ENABLED=False, SECURE_SSL_REDIRECT=False,
    STORAGES={
        'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
        'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
    })
class ProductReviewTests(TestCase):
    def setUp(self):
        self.product = Product.objects.create(naziv='Recenzija štap', cijena=50, stanje=3, sifra='7662')
        self.url = reverse('product_detail', args=[self.product.slug])
        self.submit = reverse('product_review_submit', args=[self.product.slug])
        self.user = User.objects.create_user('kupac@example.com', 'kupac@example.com', 'Lozinka-123!', first_name='Amir Hodžić')

    def test_meta_row_shows_rating_code_and_description(self):
        self.product.opis = 'Opis artikla'
        self.product.save(update_fields=['opis'])
        response = self.client.get(self.url)
        self.assertContains(response, 'class="pd-meta-row"')
        self.assertContains(response, 'href="#recenzije"')
        self.assertContains(response, '<b>7662</b>')
        self.assertContains(response, 'href="#product-description"')
        self.assertContains(response, 'Još nema recenzija')

    def test_guest_must_log_in_to_review(self):
        response = self.client.post(self.submit, {'ocjena': 5})
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse('login'), response['Location'])
        self.assertFalse(ProductReview.objects.exists())

    def buy(self, user, product):
        from decimal import Decimal
        from .models import Order, OrderItem
        order = Order.objects.create(korisnik=user, email=user.email, ime_prezime='K K', telefon='061111111',
                                     adresa='A', grad='G', status=Order.Status.POSLANA, ukupno=Decimal('50'), medjuzbir=Decimal('50'))
        OrderItem.objects.create(narudzba=order, artikal=product, naziv=product.naziv, cijena=Decimal('50'), kolicina=1)

    def test_only_buyers_can_review(self):
        self.client.force_login(self.user)
        self.client.post(self.submit, {'ocjena': 5})
        self.assertFalse(ProductReview.objects.exists())
        page = self.client.get(self.url)
        self.assertNotContains(page, 'name="ocjena"')  # nema forme na stranici artikla
        self.assertContains(page, 'Moj Klub → Moje recenzije')
        self.assertContains(page, '?recenzije=1')

    def test_customer_reviews_once_and_can_edit(self):
        self.buy(self.user, self.product)
        self.client.force_login(self.user)
        self.client.post(self.submit, {'ocjena': 4, 'komentar': 'Odličan štap'})
        self.client.post(self.submit, {'ocjena': 5, 'komentar': 'Još bolji nakon ribolova'})
        self.assertEqual(ProductReview.objects.count(), 1)
        review = ProductReview.objects.get()
        self.assertEqual((review.ocjena, review.prikazano_ime), (5, 'Amir H.'))
        response = self.client.get(self.url)
        self.assertContains(response, 'Još bolji nakon ribolova')
        self.assertContains(response, 'Broj recenzija: 1')

    def test_invalid_rating_is_rejected(self):
        self.client.force_login(self.user)
        for value in ('0', '6', 'x', ''):
            self.client.post(self.submit, {'ocjena': value})
        self.assertFalse(ProductReview.objects.exists())

    def test_average_distribution_and_hidden_reviews(self):
        for i, stars in enumerate((5, 4, 4, 1)):
            user = User.objects.create_user(f'u{i}', f'u{i}@example.com', 'x')
            ProductReview.objects.create(product=self.product, user=user, ocjena=stars, vidljiva=stars != 1)
        response = self.client.get(self.url)
        self.assertEqual(response.context['review_count'], 3)
        self.assertEqual(response.context['review_avg'], 4.3)
        self.assertEqual(response.context['review_avg_pct'], 86)
        dist = {row['stars']: row['count'] for row in response.context['review_distribution']}
        self.assertEqual(dist, {5: 1, 4: 2, 3: 0, 2: 0, 1: 0})


@override_settings(TURNSTILE_SITE_KEY='', TURNSTILE_SECRET_KEY='', SITE_PREP_ENABLED=False, SECURE_SSL_REDIRECT=False,
    MOJ_KLUB_SAMO_SUPERUSERI=False, STORAGES={
        'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
        'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
    })
class MyReviewsPopupTests(TestCase):
    def setUp(self):
        from decimal import Decimal
        from .models import Order, OrderItem
        self.user = User.objects.create_user('k@example.com', 'k@example.com', 'x', first_name='Kupac')
        self.bought = Product.objects.create(naziv='Kupljeni štap', cijena=50, stanje=3)
        self.cancelled = Product.objects.create(naziv='Otkazana rola', cijena=30, stanje=3)
        self.other = Product.objects.create(naziv='Nekupljeno', cijena=10, stanje=3)
        def order(status, product):
            o = Order.objects.create(korisnik=self.user, email=self.user.email, ime_prezime='K K', telefon='061111111',
                                     adresa='A', grad='G', status=status, ukupno=Decimal('50'), medjuzbir=Decimal('50'))
            OrderItem.objects.create(narudzba=o, artikal=product, naziv=product.naziv, cijena=Decimal('50'), kolicina=1)
        order(Order.Status.POSLANA, self.bought)
        order(Order.Status.OTKAZANA, self.cancelled)
        self.client.force_login(self.user)

    def test_popup_lists_only_ordered_products_with_empty_stars(self):
        response = self.client.get(reverse('account'))
        self.assertContains(response, 'Moje recenzije')
        self.assertContains(response, 'data-club-open="mk-my-reviews"')
        items = response.context['review_items']
        self.assertEqual([item['product'].pk for item in items], [self.bought.pk])
        self.assertEqual(items[0]['ocjena'], 0)
        self.assertContains(response, 'Ostavi recenziju')

    def test_ajax_rating_saves_and_keeps_comment(self):
        ProductReview.objects.create(product=self.bought, user=self.user, ocjena=3, komentar='Dobar')
        url = reverse('product_review_submit', args=[self.bought.slug])
        response = self.client.post(url, {'ocjena': 5}, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.json()['ok'], True)
        review = ProductReview.objects.get()
        self.assertEqual((review.ocjena, review.komentar), (5, 'Dobar'))
        bad = self.client.post(url, {'ocjena': 9}, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(bad.status_code, 400)
        page = self.client.get(reverse('account'))
        self.assertEqual(page.context['review_done'], 1)


@override_settings(TURNSTILE_SITE_KEY='', TURNSTILE_SECRET_KEY='', SITE_PREP_ENABLED=False, SECURE_SSL_REDIRECT=False,
    STORAGES={
        'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
        'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
    })
class ReviewModerationTests(TestCase):
    def setUp(self):
        self.product = Product.objects.create(naziv='Moderacija štap', cijena=50, stanje=3)
        self.rival = User.objects.create_user('rival@example.com', 'rival@example.com', 'x', first_name='Konkurent')
        self.review = ProductReview.objects.create(product=self.product, user=self.rival, ocjena=1, komentar='Loše!!!')
        self.admin = User.objects.create_superuser('boss', 'boss@example.com', 'x')
        self.edit = reverse('staff_review_edit', args=[self.review.pk])
        self.page = reverse('product_detail', args=[self.product.slug])

    def test_customer_cannot_edit_others_or_use_admin_edit(self):
        customer = User.objects.create_user('c@example.com', 'c@example.com', 'x')
        self.client.force_login(customer)
        response = self.client.post(self.edit, {'ocjena': 5, 'vidljiva': '1'})
        self.assertEqual(response.status_code, 404)
        self.review.refresh_from_db()
        self.assertEqual(self.review.ocjena, 1)
        self.assertNotContains(self.client.get(self.page), 'Uredi recenziju (admin)')

    def test_superuser_edits_and_locks_review(self):
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(self.page), 'Uredi recenziju (admin)')
        self.client.post(self.edit, {'ocjena': 4, 'komentar': 'Uređeno', 'vidljiva': '1'})
        self.review.refresh_from_db()
        self.assertEqual((self.review.ocjena, self.review.komentar, self.review.zakljucana), (4, 'Uređeno', True))
        # Konkurent više ne može vratiti negativnu ocjenu.
        self.client.force_login(self.rival)
        self.client.post(reverse('product_review_submit', args=[self.product.slug]), {'ocjena': 1, 'komentar': 'Opet loše'})
        self.review.refresh_from_db()
        self.assertEqual(self.review.ocjena, 4)

    def test_superuser_hides_and_deletes(self):
        self.client.force_login(self.admin)
        self.client.post(self.edit, {'ocjena': 1, 'komentar': 'Loše!!!'})  # bez 'vidljiva' → skrivena
        self.review.refresh_from_db()
        self.assertFalse(self.review.vidljiva)
        self.client.logout()
        self.assertNotContains(self.client.get(self.page), 'Loše!!!')
        self.client.force_login(self.admin)
        self.client.post(self.edit, {'action': 'delete'})
        self.assertFalse(ProductReview.objects.exists())


@override_settings(TURNSTILE_SITE_KEY='', TURNSTILE_SECRET_KEY='', SITE_PREP_ENABLED=False, SECURE_SSL_REDIRECT=False,
    STORAGES={
        'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
        'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
    })
class ReviewHistoryAdminTests(TestCase):
    def test_history_lists_low_ratings_first(self):
        product = Product.objects.create(naziv='Historija štap', cijena=50, stanje=3)
        for i, stars in enumerate((5, 2, 4, 1, 5)):
            user = User.objects.create_user(f'h{i}', f'h{i}@example.com', 'x')
            ProductReview.objects.create(product=product, user=user, ocjena=stars, komentar=f'kom-{stars}-{i}')
        admin = User.objects.create_superuser('boss2', 'boss2@example.com', 'x')
        self.client.force_login(admin)
        response = self.client.get(reverse('staff_loyalty_system'))
        self.assertContains(response, 'Recenzije · Istorija')
        overview = response.context['club_overview']
        self.assertEqual([r.ocjena for r in overview['reviews']], [1, 2, 4, 5, 5])
        self.assertEqual((overview['reviews_total'], overview['reviews_low']), (5, 3))
        self.assertContains(response, 'Interveniši')


@override_settings(TURNSTILE_SITE_KEY='', TURNSTILE_SECRET_KEY='', SITE_PREP_ENABLED=False, SECURE_SSL_REDIRECT=False,
    MOJ_KLUB_SAMO_SUPERUSERI=False, STORAGES={
        'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
        'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
    })
class ReviewStarsBonusTests(TestCase):
    def setUp(self):
        from decimal import Decimal
        from .models import Order, OrderItem
        self.user = User.objects.create_user('z@example.com', 'z@example.com', 'x', first_name='Zvjezdica')
        self.bought = Product.objects.create(naziv='Kupljena rola', cijena=50, stanje=3)
        self.not_bought = Product.objects.create(naziv='Nekupljena rola', cijena=50, stanje=3)
        order = Order.objects.create(korisnik=self.user, email=self.user.email, ime_prezime='Z Z', telefon='061111111',
                                     adresa='A', grad='G', status=Order.Status.POSLANA, ukupno=Decimal('50'), medjuzbir=Decimal('50'))
        OrderItem.objects.create(narudzba=order, artikal=self.bought, naziv=self.bought.naziv, cijena=Decimal('50'), kolicina=1)
        self.client.force_login(self.user)

    def stars(self):
        from .models import LoyaltyCard
        from .moj_klub import club_status
        card = LoyaltyCard.objects.filter(user=self.user).first()
        return club_status(card)['stars'] if card else 0

    def rate(self, product, value):
        return self.client.post(reverse('product_review_submit', args=[product.slug]), {'ocjena': value},
                                HTTP_X_REQUESTED_WITH='XMLHttpRequest').json()

    def test_only_five_star_rating_gives_five_stars(self):
        for value in (1, 2, 3, 4):
            self.assertEqual(self.rate(self.bought, value)['stars'], 0)
            self.assertEqual(self.stars(), 0)
        self.assertEqual(self.rate(self.bought, 5)['stars'], 5)
        self.assertEqual(self.stars(), 5)
        self.rate(self.bought, 5)  # ponovno slanje ne daje dodatne zvjezdice
        self.assertEqual(self.stars(), 5)
        self.rate(self.bought, 3)  # spuštanje ocjene uklanja nagradu
        self.assertEqual(self.stars(), 0)
        self.rate(self.bought, 5)
        from .moj_klub import club_status
        from .models import LoyaltyCard
        history = club_status(LoyaltyCard.objects.get(user=self.user))['history']
        self.assertTrue(any(row['label'] == 'Recenzija: Kupljena rola' for row in history))

    def test_products_not_ordered_cannot_be_reviewed(self):
        self.assertFalse(self.rate(self.not_bought, 5)['ok'])
        self.assertFalse(ProductReview.objects.filter(product=self.not_bought).exists())
        self.assertEqual(self.stars(), 0)

    def test_deleting_review_removes_stars_and_admin_edit_keeps_them(self):
        self.rate(self.bought, 5)
        review = ProductReview.objects.get(user=self.user)
        admin = User.objects.create_superuser('boss3', 'boss3@example.com', 'x')
        self.client.force_login(admin)
        self.client.post(reverse('staff_review_edit', args=[review.pk]), {'ocjena': 2, 'vidljiva': '1'})
        self.assertEqual(self.stars(), 5)
        self.client.post(reverse('staff_review_edit', args=[review.pk]), {'action': 'delete'})
        self.assertEqual(self.stars(), 0)
