"""Email confirmation tokens are distinct from password-reset tokens."""
from django.conf import settings
from django.contrib.auth.tokens import PasswordResetTokenGenerator
from django.core.mail import send_mail
from django.urls import reverse
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode


class EmailVerificationTokenGenerator(PasswordResetTokenGenerator):
    key_salt = 'EcommerceApp.account_verification.EmailVerificationTokenGenerator'

    def _make_hash_value(self, user, timestamp):
        return super()._make_hash_value(user, timestamp) + str(user.is_active)


verification_token_generator = EmailVerificationTokenGenerator()

# Sesija: email potvrđen linkom; nalog se aktivira prvom prijavom emailom i lozinkom.
PENDING_ACTIVATION_SESSION_KEY = 'pending_account_activation'


class VerificationEmailError(Exception):
    pass


def send_verification_email(request, user):
    path = reverse('activate', kwargs={
        'uidb64': urlsafe_base64_encode(force_bytes(user.pk)),
        'token': verification_token_generator.make_token(user),
    })
    link = request.build_absolute_uri(path)
    try:
        sent = send_mail(
            'Potvrdite email adresu — Carpologija BH',
            'Dobrodošli na Carpologija BH!\n\n'
            'Za aktivaciju naloga i prijavu kliknite na ovaj link:\n'
            f'{link}\n\nAko niste zatražili registraciju, zanemarite ovu poruku.',
            settings.DEFAULT_FROM_EMAIL, [user.email], fail_silently=False,
        )
        if sent != 1:
            raise VerificationEmailError()
    except Exception:
        # SMTP exceptions can contain credentials or tokens; never expose them.
        raise VerificationEmailError('Verifikacioni email nije poslan.') from None


def is_unverified_signup(user):
    """Nalog sa sajta koji je registrovan, ali email još nije potvrđen.

    Namjerno uzak uslov — NE obuhvata naloge koje je osoblje deaktiviralo (imaju
    Moj Klub karticu ili raniju prijavu), spojene naloge (email obrisan) ni
    ručne loyalty naloge (loy_*).
    """
    if user is None or user.is_active or user.is_staff or user.is_superuser:
        return False
    if user.last_login is not None or not (user.email or '').strip():
        return False
    if str(user.username).startswith('loy_') or not user.has_usable_password():
        return False
    from .models import LoyaltyCard
    return not LoyaltyCard.objects.filter(user=user).exists()


def find_unverified_signup(email):
    from django.contrib.auth.models import User
    from django.db.models import Q

    email = (email or '').strip().lower()
    if not email:
        return None
    for user in User.objects.filter(Q(email__iexact=email) | Q(username__iexact=email), is_active=False).order_by('-pk'):
        if is_unverified_signup(user):
            return user
    return None


def resend_verification_email(request, user, *, min_interval=60):
    """Ponovo pošalji link (najviše jednom u min_interval sekundi po nalogu). True = poslano sada."""
    from django.core.cache import cache

    key = f'verify-resend:{user.pk}'
    if not cache.add(key, 1, min_interval):
        return False
    try:
        send_verification_email(request, user)
    except VerificationEmailError:
        cache.delete(key)
        raise
    return True


def activate_verified_account(user):
    """Email potvrđen: aktiviraj nalog, napravi Moj Klub karticu i daj poklon (idempotentno)."""
    from .loyalty import osiguraj_loyalty_karticu
    from .moj_klub import grant_registration_bonus

    if not user.is_active:
        user.is_active = True
        user.save(update_fields=['is_active'])
    return grant_registration_bonus(osiguraj_loyalty_karticu(user))
