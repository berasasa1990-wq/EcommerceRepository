from django import forms
from django.conf import settings
from django.contrib.auth import authenticate
from django.contrib.auth.models import User

import re
from decimal import Decimal, InvalidOperation
from uuid import uuid4

from django.core.exceptions import ValidationError as DjangoValidationError
from .models import (
    Akcija,
    AkcijaQtyTier,
    BankovniPolog,
    Banner,
    Brand,
    Category,
    PologPazara,
    Popup,
    Product,
    SiteSettings,
    Tag,
)


class PologIznosForm(forms.ModelForm):
    class Meta:
        widgets = {
            'iznos': forms.TextInput(attrs={'inputmode': 'decimal', 'placeholder': '0,00'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.is_bound:
            name = self.add_prefix('iznos')
            self.data = self.data.copy()
            self.data[name] = self.data.get(name, '').replace(',', '.')


class PologPazaraForm(PologIznosForm):
    upisao = forms.ChoiceField(label='Ko je upisao polog?', choices=PologPazara.Upisao.choices)

    class Meta(PologIznosForm.Meta):
        model = PologPazara
        fields = ('iznos', 'upisao')


class BankovniPologForm(PologIznosForm):
    zahtjev = forms.UUIDField(widget=forms.HiddenInput, initial=uuid4)

    class Meta(PologIznosForm.Meta):
        model = BankovniPolog
        fields = ('iznos', 'zahtjev')



def _parse_flexible_number(value, *, field_label='Broj'):
    """Prihvati 10, 10.5, 10,5, 10%, ' 15 % '."""
    if value is None or value == '':
        return None
    if isinstance(value, (int, float, Decimal)):
        return Decimal(str(value))
    s = str(value).strip()
    if not s:
        return None
    s = s.replace('%', '').replace(' ', '').replace(',', '.')
    # ostavi samo prvi broj
    m = re.search(r'-?\d+(?:\.\d+)?', s)
    if not m:
        raise forms.ValidationError(f'Unesite ispravan broj za {field_label} (npr. 10 ili 10,5).')
    try:
        return Decimal(m.group(0))
    except (InvalidOperation, ValueError):
        raise forms.ValidationError(f'Unesite ispravan broj za {field_label} (npr. 10 ili 10,5).')


class FlexibleDecimalField(forms.DecimalField):
    """Decimal polje koje prihvata zarez i znak %."""

    def to_python(self, value):
        if value in self.empty_values:
            return None
        try:
            return _parse_flexible_number(value, field_label=str(self.label or 'vrijednost'))
        except forms.ValidationError:
            raise
        except Exception:
            raise forms.ValidationError('Unesite ispravan broj (npr. 10 ili 10,5).')


class AkcijaQtyTierForm(forms.ModelForm):
    """Forma za količinski tier — tolerantna na 10% / 10,5."""

    popust_postotak = FlexibleDecimalField(
        max_digits=5,
        decimal_places=2,
        min_value=Decimal('0.01'),
        max_value=Decimal('100'),
        label='Popust (%)',
        required=False,
        help_text='Npr. 10 ili 10,5 (bez obaveznog znaka %).',
    )
    quantity = forms.IntegerField(
        label='Kupi (komada)',
        required=False,
        min_value=1,
        help_text='Minimalno 2.',
    )

    class Meta:
        model = AkcijaQtyTier
        fields = ('quantity', 'popust_postotak', 'redoslijed')

    def _raw_qty_pct(self):
        if self.data is None or self.prefix is None:
            return '', ''
        p = self.prefix
        return (
            str(self.data.get(f'{p}-quantity', '') or '').strip(),
            str(self.data.get(f'{p}-popust_postotak', '') or '').strip(),
        )

    def has_changed(self):
        """Prazan red (bez količine i %) se ne smatra unosom — inače save puca."""
        qty_raw, pct_raw = self._raw_qty_pct()
        if not qty_raw and not pct_raw:
            return False
        return super().has_changed()

    def clean(self):
        cleaned = super().clean()
        qty = cleaned.get('quantity')
        pct = cleaned.get('popust_postotak')
        qty_raw, pct_raw = self._raw_qty_pct()
        # Prazan red (oba prazna) — OK, ne snima se
        if not qty_raw and not pct_raw:
            cleaned['quantity'] = None
            cleaned['popust_postotak'] = None
            return cleaned
        if qty in (None, ''):
            self.add_error('quantity', 'Unesite količinu (npr. 2).')
        elif int(qty) < 2:
            self.add_error('quantity', 'Količina mora biti barem 2.')
        if pct in (None, ''):
            self.add_error('popust_postotak', 'Unesite popust u % (npr. 10).')
        else:
            try:
                pct_dec = Decimal(pct)
            except Exception:
                pct_dec = None
            if pct_dec is not None and pct_dec <= 0:
                self.add_error('popust_postotak', 'Popust mora biti veći od 0.')
            elif pct_dec is not None and pct_dec > 100:
                self.add_error('popust_postotak', 'Popust ne može biti preko 100%.')
        return cleaned


class AkcijaAdminForm(forms.ModelForm):
    """
    Za „Kupi više”: jednostavna polja količina → %.
    """

    popust_postotak = FlexibleDecimalField(
        required=False, min_value=0, max_value=100, max_digits=5,
        decimal_places=2, label='Popust (%)',
    )

    qty_2_popust = FlexibleDecimalField(
        required=False,
        max_digits=5,
        decimal_places=2,
        min_value=Decimal('0.01'),
        max_value=Decimal('100'),
        label='Kupi 2 komada — popust (%)',
        help_text='Npr. 10 = -10% kad kupac uzme 2 komada. Prazno = nema te opcije.',
    )
    qty_3_popust = FlexibleDecimalField(
        required=False,
        max_digits=5,
        decimal_places=2,
        min_value=Decimal('0.01'),
        max_value=Decimal('100'),
        label='Kupi 3 komada — popust (%)',
        help_text='Npr. 20 = -20% za 3 komada.',
    )
    qty_4_popust = FlexibleDecimalField(
        required=False,
        max_digits=5,
        decimal_places=2,
        min_value=Decimal('0.01'),
        max_value=Decimal('100'),
        label='Kupi 4 komada — popust (%)',
        help_text='Opcionalno.',
    )
    qty_5_popust = FlexibleDecimalField(
        required=False,
        max_digits=5,
        decimal_places=2,
        min_value=Decimal('0.01'),
        max_value=Decimal('100'),
        label='Kupi 5 komada — popust (%)',
        help_text='Opcionalno.',
    )
    qty_6_popust = FlexibleDecimalField(
        required=False,
        max_digits=5,
        decimal_places=2,
        min_value=Decimal('0.01'),
        max_value=Decimal('100'),
        label='Kupi 6 komada — popust (%)',
        help_text='Opcionalno.',
    )

    class Meta:
        model = Akcija
        fields = '__all__'

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        tip = (self.data.get('tip') if self.is_bound else self.initial.get('tip')) or getattr(self.instance, 'tip', None)
        if self.is_bound:
            if tip in (Akcija.Tip.QTY_DEAL,):
                self.fields.pop('popust_postotak', None)
            if tip != Akcija.Tip.QTY_DEAL:
                for quantity in range(2, 7):
                    self.fields.pop(f'qty_{quantity}_popust', None)
        for _lock_name in ('artikal', 'gratis_artikal', 'popust_postotak', 'tip'):
            if _lock_name in self.fields:
                self.fields[_lock_name].disabled = False
        if 'artikal' in self.fields:
            self.fields['artikal'].required = False
            self.fields['artikal'].label = '1. Trigger artikal'
            self.fields['artikal'].help_text = 'Možeš promijeniti bez brisanja akcije — pretraži i odaberi drugi, pa Sačuvaj. + Ponuda: kad kupac doda OVAJ artikal u korpu, iskače popup. Kupi više: artikal na koji važi količinski %. Bundle: samo ako je trigger „odabrani trigger artikal”.'
            if tip == Akcija.Tip.PONUDA:
                self.fields['artikal'].label = '1. Trigger (dodaj u korpu → popup)'
        if 'popust_postotak' in self.fields:
            self.fields['popust_postotak'].required = False
            self.fields['popust_postotak'].label = '2. Popust (%) — opcionalno'
            self.fields['popust_postotak'].help_text = '+ Ponuda: % snizenja na DRUGI (ponuda) artikal kad kupac kaže DA. Prazno = redovna cijena (bez popusta). Bundle: % na set (ako linija nema svoj %).'
            if tip == Akcija.Tip.PONUDA:
                self.fields['popust_postotak'].label = '2. Popust % na ponudu (opcionalno)'
        if 'gratis_artikal' in self.fields:
            self.fields['gratis_artikal'].required = False
            self.fields['gratis_artikal'].label = '3. Ponuda artikal (popup)'
            self.fields['gratis_artikal'].help_text = 'Možeš promijeniti bez brisanja akcije. + Ponuda: artikal koji se nudi u popupu nakon dodavanja triggera (s % iz polja 2, ili bez %). Mora biti na stanju da se popup prikaže.'
            if tip == Akcija.Tip.PONUDA:
                self.fields['gratis_artikal'].label = '3. Artikal u ponudi (sa ili bez %)'
        if tip == Akcija.Tip.POSLIJE_NARUDZBE and 'popust_postotak' in self.fields:
            self.fields['popust_postotak'].label = 'Popust na dodatne artikle (%)'
            self.fields['popust_postotak'].help_text = 'Samo za narudžbe pouzećem. Artikle dodajte u tabelu ispod; svaka stavka može imati svoj popust.'
        if tip == Akcija.Tip.AKCIJSKA:
            if 'popust_postotak' in self.fields:
                self.fields['popust_postotak'].label = 'Popust (%) na ponudu'
                self.fields['popust_postotak'].help_text = 'Za kompletan lager unesite obavezan procenat. Kod odabranih artikala svaka stavka može imati svoj procenat.'
            if 'trajanje_sati' in self.fields:
                self.fields['trajanje_sati'].help_text = 'Koliko sati ponuda traje od početka.'
            if 'pocetak' in self.fields:
                self.fields['pocetak'].help_text = 'Za kompletan lager unesite datum i vrijeme. Za odabrane artikle prazno znači vrijeme spremanja.'
        instance = getattr(self, 'instance', None)
        if instance and instance.pk and (getattr(instance, 'tip', None) == Akcija.Tip.QTY_DEAL):
            for tier in instance.qty_tiers.all():
                try:
                    q = int(tier.quantity)
                except (TypeError, ValueError):
                    continue
                if 2 <= q <= 6:
                    field_name = f'qty_{q}_popust'
                    if field_name in self.fields and tier.popust_postotak is not None:
                        self.fields[field_name].initial = tier.popust_postotak


    def qty_deal_tiers_from_form(self):
        """Lista (quantity, popust) iz jednostavnih polja."""
        rows = []
        for q in (2, 3, 4, 5, 6):
            pct = self.cleaned_data.get(f'qty_{q}_popust')
            if pct is None or pct == '':
                continue
            try:
                pct_dec = Decimal(pct)
            except Exception:
                continue
            if pct_dec <= 0:
                continue
            rows.append((q, pct_dec))
        return rows

    def _allow_inactive_if_current(self, product, *, field_name):
        """Pri izmjeni akcije zadrži i neaktivan artikal ako je već bio odabran."""
        if not product or product.aktivan:
            return True
        inst = getattr(self, 'instance', None)
        if not inst or not inst.pk:
            return False
        current_id = getattr(inst, f'{field_name}_id', None)
        return current_id == product.pk

    def clean_artikal(self):
        artikal = self.cleaned_data.get('artikal')
        tip = self.cleaned_data.get('tip') or getattr(self.instance, 'tip', None)
        if tip == Akcija.Tip.BUNDLE:
            if artikal and (not artikal.aktivan) and (not self._allow_inactive_if_current(artikal, field_name='artikal')):
                raise forms.ValidationError('Artikal mora biti aktivan na sajtu.')
            return artikal
        if tip == Akcija.Tip.QTY_DEAL and (not artikal):
            raise forms.ValidationError('Odaberite artikal (možeš ga kasnije zamijeniti).')
        if tip == Akcija.Tip.PONUDA and (not artikal):
            raise forms.ValidationError('Odaberite trigger artikal — kad se doda u korpu, iskače ponuda.')
        if artikal and (not artikal.aktivan) and (not self._allow_inactive_if_current(artikal, field_name='artikal')):
            raise forms.ValidationError('Artikal mora biti aktivan, ili zadrži postojeći odabir.')
        return artikal

    def clean_gratis_artikal(self):
        gratis = self.cleaned_data.get('gratis_artikal')
        tip = self.cleaned_data.get('tip') or getattr(self.instance, 'tip', None)
        if tip == Akcija.Tip.PONUDA:
            if not gratis:
                raise forms.ValidationError(
                    'Odaberite ponudu artikal (drugi artikal u popupu, sa ili bez %).'
                )
            if not gratis.aktivan and not self._allow_inactive_if_current(
                gratis, field_name='gratis_artikal',
            ):
                raise forms.ValidationError(
                    'Ponuda artikal mora biti aktivan, ili zadrži postojeći odabir.'
                )
        elif gratis and not gratis.aktivan and not self._allow_inactive_if_current(
            gratis, field_name='gratis_artikal',
        ):
            raise forms.ValidationError('Artikal mora biti aktivan na sajtu.')
        return gratis

    def clean(self):
        cleaned = super().clean()
        tip = cleaned.get('tip') or getattr(self.instance, 'tip', None)
        if not tip:
            return cleaned
        if tip not in Akcija.ACTIVE_TIPS:
            self.add_error('tip', 'Dozvoljeni tipovi: Pop-up bundle, Kupi više, + Ponuda, Akcijska ponuda, Poslije narudžbe.')
            return cleaned
        if tip == Akcija.Tip.PLUS_PERCENT:
            products = cleaned.get('plus_artikli')
            category = cleaned.get('kategorija')
            if not products and not category:
                self.add_error('plus_artikli', 'Odaberite artikle ili kategoriju.')
            if products and category:
                self.add_error('kategorija', 'Odaberite artikle ili kategoriju, ne oboje.')
            if not cleaned.get('popust_postotak'):
                self.add_error('popust_postotak', 'Unesite popust veći od 0% (najviše 100%).')
        if tip == Akcija.Tip.BUNDLE:
            trigger = cleaned.get('bundle_trigger') or Akcija.BundleTrigger.DELAY
            if trigger == Akcija.BundleTrigger.TRIGGER_PRODUCT and (not cleaned.get('artikal')):
                self.add_error('artikal', 'Odaberite trigger artikal.')
            if trigger == Akcija.BundleTrigger.CATEGORY and (not cleaned.get('kategorija')):
                self.add_error('kategorija', 'Odaberite trigger kategoriju.')
        if tip == Akcija.Tip.AKCIJSKA:
            if cleaned.get('kompletan_lager'):
                start = cleaned.get('pocetak')
                end = cleaned.get('kraj_lagera')
                if not cleaned.get('popust_postotak'):
                    self.add_error('popust_postotak', 'Unesite popust veći od 0%.')
                if not start:
                    self.add_error('pocetak', 'Unesite datum i vrijeme početka.')
                if not end:
                    self.add_error('kraj_lagera', 'Unesite datum i vrijeme završetka.')
                elif start and end <= start:
                    self.add_error('kraj_lagera', 'Završetak mora biti nakon početka.')
            elif not cleaned.get('trajanje_sati'):
                self.add_error('trajanje_sati', 'Unesite trajanje akcijske ponude u satima.')
        elif tip == Akcija.Tip.QTY_DEAL:
            if not cleaned.get('artikal'):
                self.add_error('artikal', 'Odaberite artikal za količinski popust.')
            tiers = []
            for q in (2, 3, 4, 5, 6):
                pct = cleaned.get(f'qty_{q}_popust')
                if pct is not None and pct != '':
                    tiers.append(q)
            if not tiers:
                self.add_error('qty_2_popust', 'Unesi barem jedan popust — npr. kod „Kupi 2 komada” upiši 10, ili kod „Kupi 3 komada” upiši 20.')
        elif tip == Akcija.Tip.PONUDA:
            if not cleaned.get('artikal'):
                self.add_error('artikal', 'Odaberite trigger artikal (popup samo pri dodavanju u korpu).')
            if not cleaned.get('gratis_artikal'):
                self.add_error('gratis_artikal', 'Odaberite artikal u ponudi.')
            trigger = cleaned.get('artikal')
            offer = cleaned.get('gratis_artikal')
            if trigger and offer and (trigger.pk == offer.pk):
                self.add_error('gratis_artikal', 'Ponuda artikal mora biti drugačiji od trigger artikla.')
            pct = cleaned.get('popust_postotak')
            if pct is not None and pct != '':
                try:
                    pct_dec = Decimal(pct)
                except Exception:
                    pct_dec = None
                if pct_dec is not None and pct_dec <= 0:
                    self.add_error('popust_postotak', 'Popust mora biti veći od 0, ili ostavi prazno.')
                elif pct_dec is not None and pct_dec > 100:
                    self.add_error('popust_postotak', 'Popust ne može biti preko 100%.')
        return cleaned

    def save_qty_deal_tiers(self, akcija):
        """
        Snimi polja 2–6 kom → %.
        Obrisano polje (prazno) = obriši taj tier iz baze i sačuvaj ostale.
        """
        if not akcija or not akcija.pk:
            return
        if akcija.tip != Akcija.Tip.QTY_DEAL:
            akcija.qty_tiers.all().delete()
            return

        # cleaned_data može nedostajati ako clean nije prošao — koristi data
        wanted = {}
        if hasattr(self, 'cleaned_data') and self.cleaned_data is not None:
            wanted = {q: pct for q, pct in self.qty_deal_tiers_from_form()}
        else:
            # fallback iz raw POST
            for q in (2, 3, 4, 5, 6):
                raw = self.data.get(f'qty_{q}_popust') if hasattr(self, 'data') else None
                if raw is None or str(raw).strip() == '':
                    continue
                try:
                    pct_dec = _parse_flexible_number(raw)
                except Exception:
                    continue
                if pct_dec is not None and pct_dec > 0:
                    wanted[q] = pct_dec

        # Eksplicitno obriši sve što nije više u formi (npr. obrisana opcija 3 kom)
        keep_qty = list(wanted.keys())
        if keep_qty:
            akcija.qty_tiers.exclude(quantity__in=keep_qty).delete()
        else:
            akcija.qty_tiers.all().delete()

        for q, pct in wanted.items():
            AkcijaQtyTier.objects.update_or_create(
                akcija=akcija,
                quantity=q,
                defaults={
                    'popust_postotak': pct,
                    'redoslijed': q,
                },
            )





class PopupAdminForm(forms.ModelForm):
    class Meta:
        model = Popup
        fields = '__all__'

    def clean(self):
        cleaned_data = super().clean()
        tip = cleaned_data.get('tip')
        if tip == Popup.Tip.AKCIJA:
            for field, label in (
                ('akcija_sati', 'Trajanje akcije (sati)'),
                ('akcija_pocetak', 'Početak akcije'),
                ('akcija_artikal', 'Artikal u akciji'),
            ):
                if not cleaned_data.get(field):
                    self.add_error(field, f'Obavezno za akcijski pop-up ({label}).')
            # New conditional discount fields are optional but recommended together
            popust = cleaned_data.get('akcija_popust_postotak')
            prag = cleaned_data.get('akcija_prag_iznos')
            if (popust is not None and prag is None) or (popust is None and prag is not None):
                self.add_error(None, 'Za uslovni popust morate unijeti i % popusta i prag iznosa.')
        elif tip == Popup.Tip.SLIKA:
            has_slika = bool(cleaned_data.get('slika')) or bool(getattr(self.instance, 'slika', None))
            if not has_slika:
                self.add_error('slika', 'Obavezno za pop-up sa slikom.')
        return cleaned_data


class BannerAdminForm(forms.ModelForm):
    class Meta:
        model = Banner
        fields = '__all__'
        labels = {'slika_mobilna': 'Slika za telefon'}

    def clean_video(self):
        video = self.cleaned_data.get('video')
        if not video:
            return video
        from django.core.exceptions import ValidationError as DjangoValidationError
        from .utils.videos import validate_banner_video
        try:
            validate_banner_video(video)
        except DjangoValidationError as exc:
            raise forms.ValidationError(exc.messages) from exc
        return video

    def clean(self):
        cleaned_data = super().clean()
        slika = cleaned_data.get('slika')
        video = cleaned_data.get('video')
        has_slika = bool(slika) or bool(getattr(self.instance, 'slika', None))
        has_video = bool(video) or bool(getattr(self.instance, 'video', None))
        if not has_slika and not has_video:
            raise forms.ValidationError('Banner mora imati sliku ili video.')

        cijena_od = cleaned_data.get('filter_cijena_od')
        cijena_do = cleaned_data.get('filter_cijena_do')
        if cijena_od is not None and cijena_do is not None and cijena_od > cijena_do:
            raise forms.ValidationError('Min. cijena ne može biti veća od maks. cijene.')
        has_destination = bool((cleaned_data.get('link') or '').strip()) or bool(cleaned_data.get('kategorija'))
        if (cijena_od is not None or cijena_do is not None) and not has_destination:
            raise forms.ValidationError('Za filter cijene odaberite kategoriju ili unesite link.')
        return cleaned_data

    def save(self, commit=True):
        instance = super().save(commit=False)
        if commit:
            try:
                instance.save()
            except ValueError as exc:
                raise forms.ValidationError({'slika': str(exc)}) from exc
            except Exception as exc:
                raise forms.ValidationError({'video': str(exc)}) from exc
        return instance


def _turnstile_enabled():
    return bool(
        getattr(settings, 'TURNSTILE_SITE_KEY', '')
        and getattr(settings, 'TURNSTILE_SECRET_KEY', '')
    )


def _configure_turnstile_field(form):
    """Turnstile obavezan samo kad je konfigurisan (preskočen lokalno / DEBUG)."""
    field = form.fields.get('cf_turnstile_response')
    if not field:
        return
    if _turnstile_enabled():
        field.required = True
    else:
        field.required = False


class RegisterForm(forms.Form):
    ime_prezime = forms.CharField(
        label='Ime i prezime',
        max_length=User._meta.get_field('first_name').max_length,
        widget=forms.TextInput(attrs={'class': 'form-input', 'placeholder': 'Ime i prezime'}),
    )
    email = forms.EmailField(
        max_length=User._meta.get_field('username').max_length,
        label='Email',
        widget=forms.EmailInput(attrs={'class': 'form-input', 'placeholder': 'email@primjer.ba'}),
    )
    telefon = forms.CharField(
        label='Telefon',
        max_length=10,
        required=False,
        strip=False,
        widget=forms.TextInput(attrs={
            'class': 'form-input',
            'placeholder': '061234567',
            'inputmode': 'numeric',
            'pattern': r'06[0-9]{7,8}',
            'maxlength': '10',
        }),
    )
    lozinka = forms.CharField(
        strip=False,
        label='Lozinka',
        min_length=8,
        widget=forms.PasswordInput(attrs={'class': 'form-input', 'placeholder': 'Min. 8 znakova'}),
    )
    lozinka_potvrda = forms.CharField(
        strip=False,
        label='Potvrdite lozinku',
        widget=forms.PasswordInput(attrs={'class': 'form-input', 'placeholder': 'Ponovite lozinku'}),
    )
    cf_turnstile_response = forms.CharField(
        required=False,
        widget=forms.HiddenInput(),
        error_messages={
            'required': 'Molimo potvrdite da niste robot (Turnstile).'
        }
    )

    def __init__(self, *args, **kwargs):
        self.pending_user = None
        super().__init__(*args, **kwargs)
        _configure_turnstile_field(self)

    def clean_email(self):
        from .loyalty import email_vec_registrovan

        from .account_verification import find_unverified_signup

        email = self.cleaned_data['email'].strip().lower()
        # Registrovan ranije, ali email nikad potvrđen: dozvoli ponovnu registraciju
        # (ažurira taj nalog i šalje novi link) umjesto da kupac ostane zaključan.
        self.pending_user = find_unverified_signup(email)
        exclude = self.pending_user.pk if self.pending_user else None
        if User.objects.filter(username__iexact=email).exclude(pk=exclude).exists():
            raise forms.ValidationError('Korisnik s ovim emailom već postoji. Prijavite se ili obnovite lozinku.')
        # Jedan email = jedan nalog (i kada je email na kartici izdatoj u radnji).
        if email_vec_registrovan(email, exclude_user_id=exclude):
            raise forms.ValidationError('Korisnik s ovim emailom već postoji. Prijavite se ili obnovite lozinku.')
        return email

    def clean_telefon(self):
        from .loyalty import telefon_vec_registrovan, validiraj_ba_mobilni

        raw = self.cleaned_data.get('telefon', '')
        try:
            local, _e164 = validiraj_ba_mobilni(raw, required=False)
        except ValueError as exc:
            raise forms.ValidationError(str(exc)) from exc
        # Jedan telefon = jedan nalog (i kada je broj na kartici izdatoj u radnji).
        pending = getattr(self, 'pending_user', None)
        if local and telefon_vec_registrovan(local, exclude_user_id=pending.pk if pending else None):
            raise forms.ValidationError('Ovaj broj telefona je već registrovan — isti telefon nije dozvoljen.')
        return local

    def clean(self):
        cleaned = super().clean()
        lozinka = cleaned.get('lozinka')
        potvrda = cleaned.get('lozinka_potvrda')
        if lozinka and potvrda and lozinka != potvrda:
            self.add_error('lozinka_potvrda', 'Lozinke se ne podudaraju.')
        return cleaned


class LoginForm(forms.Form):
    email = forms.EmailField(
        label='Email',
        widget=forms.EmailInput(attrs={'class': 'form-input', 'placeholder': 'email@primjer.ba', 'autofocus': True}),
    )
    lozinka = forms.CharField(
        strip=False,
        label='Lozinka',
        widget=forms.PasswordInput(attrs={'class': 'form-input', 'placeholder': 'Lozinka'}),
    )
    cf_turnstile_response = forms.CharField(
        required=False,
        widget=forms.HiddenInput(),
        error_messages={
            'required': 'Molimo potvrdite da niste robot (Turnstile).'
        }
    )

    def __init__(self, *args, request=None, **kwargs):
        self.request = request
        self.user = None
        self.activating = False
        self.unverified_user = None
        super().__init__(*args, **kwargs)
        _configure_turnstile_field(self)

    def _pending_activation_user(self, email, lozinka):
        """Neaktivan nalog čiji je email potvrđen aktivacionim linkom u ovoj sesiji."""
        from .account_verification import PENDING_ACTIVATION_SESSION_KEY, verification_token_generator
        session = getattr(self.request, 'session', None)
        pending = session.get(PENDING_ACTIVATION_SESSION_KEY) if session is not None else None
        if not isinstance(pending, dict):
            return None
        user = User.objects.filter(pk=pending.get('uid'), is_active=False).first()
        if (
            user is None
            or email not in {(user.email or '').lower(), (user.username or '').lower()}
            or not user.has_usable_password()
            or not user.check_password(lozinka)
            or not verification_token_generator.check_token(user, pending.get('token') or '')
        ):
            return None
        return user

    def clean(self):
        cleaned = super().clean()
        email = cleaned.get('email', '').strip().lower()
        lozinka = cleaned.get('lozinka')
        if not email or not lozinka:
            return cleaned

        # Manual loyalty records and merged accounts can share an email.
        # Authenticate every active account instead of trusting the first row.
        from django.db.models import Q
        matches = []
        for user in User.objects.filter(
            Q(email__iexact=email) | Q(username__iexact=email), is_active=True,
        ).order_by('pk'):
            if not user.has_usable_password():
                continue
            authenticated = authenticate(self.request, username=user.username, password=lozinka)
            if authenticated is not None:
                matches.append(authenticated)
        if not matches:
            pending_user = self._pending_activation_user(email, lozinka)
            if pending_user is not None:
                self.user = pending_user
                self.activating = True
                return cleaned
            from .account_verification import find_unverified_signup
            unverified = find_unverified_signup(email)
            if unverified is not None and unverified.check_password(lozinka):
                self.unverified_user = unverified
                raise forms.ValidationError(
                    'Vaš email još nije potvrđen. Poslali smo vam novi link za potvrdu na '
                    f'{unverified.email} — kliknite ga, pa se prijavite. Provjerite i spam folder.',
                    code='unverified',
                )
            raise forms.ValidationError('Pogrešan email ili lozinka.')
        if len(matches) > 1:
            # Više aktivnih naloga s istim emailom i lozinkom (spojeni/ručni zapisi):
            # uvijek isti, predvidiv izbor — nalog sa sajta (username = email), pa zadnja prijava.
            matches.sort(key=lambda u: (
                (u.username or '').lower() != email,
                -(u.last_login.timestamp() if u.last_login else 0),
                u.pk,
            ))
        self.user = matches[0]
        return cleaned


class LoyaltyIssueForm(forms.Form):
    ime = forms.CharField(
        label='Ime',
        max_length=100,
        widget=forms.TextInput(attrs={
            'class': 'form-input',
            'placeholder': 'npr. Amira',
            'autocomplete': 'given-name',
        }),
    )
    prezime = forms.CharField(
        label='Prezime',
        max_length=100,
        widget=forms.TextInput(attrs={
            'class': 'form-input',
            'placeholder': 'npr. Hadžić',
            'autocomplete': 'family-name',
        }),
    )
    telefon = forms.CharField(
        label='Mobilni telefon',
        max_length=10,
        strip=False,
        help_text='Obavezno 06 i broj, bez razmaka (npr. 061234567). Isti telefon nije dozvoljen.',
        widget=forms.TextInput(attrs={
            'class': 'form-input',
            'placeholder': '061234567',
            'autocomplete': 'tel',
            'inputmode': 'numeric',
            'pattern': r'06[0-9]{7,8}',
            'maxlength': '10',
        }),
    )
    email = forms.EmailField(
        label='Email',
        max_length=254,
        required=False,
        widget=forms.EmailInput(attrs={
            'class': 'form-input',
            'placeholder': 'opcionalno — npr. amira@email.com',
            'autocomplete': 'email',
        }),
    )

    def clean_telefon(self):
        from .loyalty import telefon_na_rucnoj_loyalty, validiraj_ba_mobilni

        telefon = self.cleaned_data.get('telefon', '')
        try:
            local, _e164 = validiraj_ba_mobilni(telefon)
        except ValueError as exc:
            raise forms.ValidationError(str(exc)) from exc
        if telefon_na_rucnoj_loyalty(local):
            raise forms.ValidationError(
                'Ovaj broj telefona je već registrovan — isti telefon nije dozvoljen.'
            )
        # Vrati normalizirani 06… za spremanje
        return local

    def clean_email(self):
        from .loyalty import email_na_rucnoj_loyalty

        email = (self.cleaned_data.get('email') or '').strip().lower()
        if not email:
            return ''
        if email_na_rucnoj_loyalty(email):
            raise forms.ValidationError(
                'Ovaj email je već registrovan na loyalty karticu — '
                'dupli email nije dozvoljen.'
            )
        return email

    def clean(self):
        cleaned = super().clean()
        from .loyalty import email_na_rucnoj_loyalty, telefon_na_rucnoj_loyalty

        telefon = (cleaned.get('telefon') or '').strip()
        email = (cleaned.get('email') or '').strip().lower()
        if telefon and telefon_na_rucnoj_loyalty(telefon):
            self.add_error(
                'telefon',
                'Ovaj broj telefona je već registrovan — isti telefon nije dozvoljen.',
            )
        if email and email_na_rucnoj_loyalty(email):
            self.add_error(
                'email',
                'Ovaj email je već registrovan — dupli email nije dozvoljen.',
            )
        return cleaned


class ProfileForm(forms.Form):
    """Korisnički nalog — email obavezan."""
    ime_prezime = forms.CharField(
        label='Ime i prezime',
        max_length=200,
        widget=forms.TextInput(attrs={'class': 'form-input'}),
    )
    email = forms.EmailField(
        label='Email',
        widget=forms.EmailInput(attrs={'class': 'form-input'}),
    )
    telefon = forms.CharField(
        label='Telefon',
        max_length=10,
        required=False,
        strip=False,
        widget=forms.TextInput(attrs={
            'class': 'form-input',
            'placeholder': '061234567',
            'inputmode': 'numeric',
            'pattern': r'06[0-9]{7,8}',
            'maxlength': '10',
        }),
    )
    adresa = forms.CharField(
        label='Adresa',
        required=False,
        widget=forms.TextInput(attrs={'class': 'form-input'}),
    )
    grad = forms.CharField(
        label='Grad',
        max_length=100,
        required=False,
        widget=forms.TextInput(attrs={'class': 'form-input'}),
    )
    postanski_broj = forms.CharField(
        label='Poštanski broj',
        max_length=20,
        required=False,
        widget=forms.TextInput(attrs={'class': 'form-input'}),
    )

    def __init__(self, *args, exclude_user_id=None, **kwargs):
        self.exclude_user_id = exclude_user_id
        super().__init__(*args, **kwargs)

    def clean_telefon(self):
        from .loyalty import telefon_vec_registrovan, validiraj_ba_mobilni

        raw = self.cleaned_data.get('telefon', '')
        try:
            local, _e164 = validiraj_ba_mobilni(raw, required=False)
        except ValueError as exc:
            raise forms.ValidationError(str(exc)) from exc
        if local and telefon_vec_registrovan(local, exclude_user_id=self.exclude_user_id):
            raise forms.ValidationError(
                'Ovaj broj telefona je već registrovan — isti telefon nije dozvoljen.'
            )
        return local


class StaffLoyaltyProfileForm(forms.Form):
    """
    Staff: lični podaci na loyalty kartici — nijedno polje nije obavezno.
    Prazno = ne mijenjaj / sačuvaj prazno (osim kad se postavlja nova vrijednost).
    """
    ime_prezime = forms.CharField(
        label='Ime i prezime',
        max_length=200,
        required=False,
        widget=forms.TextInput(attrs={
            'class': 'form-input',
            'placeholder': 'Opcionalno',
        }),
    )
    email = forms.EmailField(
        label='Email',
        required=False,
        widget=forms.EmailInput(attrs={
            'class': 'form-input',
            'placeholder': 'Opcionalno',
        }),
    )
    telefon = forms.CharField(
        label='Telefon',
        max_length=10,
        required=False,
        strip=False,
        widget=forms.TextInput(attrs={
            'class': 'form-input',
            'placeholder': '061234567',
            'inputmode': 'numeric',
            'pattern': r'06[0-9]{7,8}',
            'maxlength': '10',
        }),
    )
    adresa = forms.CharField(
        label='Adresa',
        required=False,
        widget=forms.TextInput(attrs={
            'class': 'form-input',
            'placeholder': 'Opcionalno',
        }),
    )
    grad = forms.CharField(
        label='Grad',
        max_length=100,
        required=False,
        widget=forms.TextInput(attrs={
            'class': 'form-input',
            'placeholder': 'Opcionalno',
        }),
    )
    postanski_broj = forms.CharField(
        label='Poštanski broj',
        max_length=20,
        required=False,
        widget=forms.TextInput(attrs={
            'class': 'form-input',
            'placeholder': 'Opcionalno',
        }),
    )

    def __init__(self, *args, exclude_user_id=None, **kwargs):
        self.exclude_user_id = exclude_user_id
        super().__init__(*args, **kwargs)

    def clean_email(self):
        from .loyalty import email_vec_registrovan

        email = (self.cleaned_data.get('email') or '').strip().lower()
        if not email:
            return ''
        if email_vec_registrovan(email, exclude_user_id=self.exclude_user_id):
            raise forms.ValidationError(
                'Ovaj email je već na drugoj loyalty kartici — dupli email nije dozvoljen.'
            )
        return email

    def clean_telefon(self):
        from .loyalty import telefon_na_rucnoj_loyalty, validiraj_ba_mobilni

        telefon = self.cleaned_data.get('telefon') or ''
        if not telefon:
            return ''
        try:
            local, _e164 = validiraj_ba_mobilni(telefon)
        except ValueError as exc:
            raise forms.ValidationError(str(exc)) from exc
        from .loyalty import telefon_vec_registrovan
        if telefon_vec_registrovan(local, exclude_user_id=self.exclude_user_id):
            raise forms.ValidationError(
                'Ovaj broj telefona je već registrovan — isti telefon nije dozvoljen.'
            )
        return local


class CouponForm(forms.Form):
    kod = forms.CharField(
        label='Broj kartice',
        max_length=20,
        required=False,
        widget=forms.TextInput(attrs={
            'class': 'form-input',
            'placeholder': 'Unesite broj loyalty kartice',
            'autocomplete': 'off',
            'inputmode': 'text',
            'autocapitalize': 'characters',
        }),
    )

    def clean_kod(self):
        kod = self.cleaned_data.get('kod', '').strip().upper()
        if not kod:
            raise forms.ValidationError('Unesite broj kartice.')
        return kod.upper()


class WebBuyerCouponForm(CouponForm):
    postotak = forms.DecimalField(min_value=Decimal('0.01'), max_value=Decimal('100'),
                                  max_digits=5, decimal_places=2)

    def clean_kod(self):
        kod = super().clean_kod()
        if not re.fullmatch(r'[A-Z0-9_-]+', kod):
            raise forms.ValidationError('Kod može sadržavati slova A–Z, brojeve, crticu i donju crtu.')
        return kod


class CheckoutForm(forms.Form):
    payment_method = forms.ChoiceField(label='Način plaćanja', required=False,
        choices=[('cod', 'Pouzećem — plaćanje prilikom preuzimanja'),
                 ('card', 'Karticom — Visa / Mastercard (Monri)')], initial='cod',
        widget=forms.RadioSelect)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from .monri import configured
        self.card_payment_available = configured()

    def clean_payment_method(self):
        method = self.cleaned_data.get('payment_method') or 'cod'
        if method == 'card' and not self.card_payment_available:
            raise forms.ValidationError(
                'Kartično plaćanje trenutno nije dostupno. Odaberite plaćanje pouzećem.')
        return method

    def clean(self):
        data = super().clean()
        if data.get('payment_method') == 'card' and not data.get('email'):
            self.add_error('payment_method', 'Za kartično plaćanje unesite email adresu.')
        return data

    ime_prezime = forms.CharField(
        label='Ime i prezime', max_length=200,
        widget=forms.TextInput(attrs={'class': 'form-input', 'placeholder': 'Ime i prezime'}),
    )
    email = forms.EmailField(
        label='Email', required=True,
        widget=forms.EmailInput(attrs={'class': 'form-input', 'placeholder': 'email@primjer.ba'}),
    )
    telefon = forms.CharField(
        label='Telefon', max_length=10, strip=False,
        widget=forms.TextInput(attrs={
            'class': 'form-input',
            'placeholder': '061234567',
            'inputmode': 'numeric',
            'pattern': r'06[0-9]{7,8}',
            'maxlength': '10',
        }),
    )
    adresa = forms.CharField(
        label='Adresa',
        widget=forms.TextInput(attrs={'class': 'form-input', 'placeholder': 'Ulica i broj'}),
    )
    grad = forms.CharField(
        label='Grad', max_length=100,
        widget=forms.TextInput(attrs={'class': 'form-input', 'placeholder': 'Grad'}),
    )
    postanski_broj = forms.CharField(
        label='Poštanski broj', max_length=20, required=True,
        widget=forms.TextInput(attrs={'class': 'form-input', 'placeholder': '71000'}),
    )
    napomena = forms.CharField(
        label='Napomena', required=False,
        widget=forms.Textarea(attrs={'class': 'form-input form-textarea', 'rows': 3, 'placeholder': 'Opcionalno'}),
    )

    def clean_telefon(self):
        from .loyalty import validiraj_ba_mobilni

        try:
            local, _e164 = validiraj_ba_mobilni(self.cleaned_data.get('telefon', ''))
        except ValueError as exc:
            raise forms.ValidationError(str(exc)) from exc
        return local




class MergeProductsForm(forms.Form):
    glavni_artikal = forms.ModelChoiceField(
        label='Glavni artikal (zadržava sliku)',
        queryset=Product.objects.none(),
        widget=forms.RadioSelect,
    )
    naziv = forms.CharField(
        label='Naziv spojenog artikla (opcionalno)',
        required=False,
        max_length=200,
        widget=forms.TextInput(attrs={'class': 'odoo-select', 'placeholder': 'Ostavite prazno za naziv glavnog artikla'}),
    )

    def __init__(self, *args, selected_products=None, **kwargs):
        super().__init__(*args, **kwargs)
        if selected_products is not None:
            self.fields['glavni_artikal'].queryset = selected_products
            self.fields['glavni_artikal'].initial = selected_products.first()


class BulkAssignCategoryForm(forms.Form):
    """
    Jedna kategorija → svi označeni artikli (admin akcija).
    Prikazuje putanju roditelj → potkategorija.
    """
    kategorija = forms.ModelChoiceField(
        label='Kategorija / potkategorija',
        queryset=Category.objects.filter(aktivan=True).select_related(
            'roditelj', 'roditelj__roditelj',
        ).order_by('redoslijed', 'naziv'),
        widget=forms.Select(attrs={
            'class': 'odoo-select',
            'style': 'min-width: min(100%, 520px); max-width: 100%;',
        }),
        empty_label='— Odaberi kategoriju —',
        help_text=(
            'Odabrana kategorija se dodjeljuje SVIM označenim artiklima. '
            'Postojeća kategorija se zamjenjuje.'
        ),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        field = self.fields['kategorija']

        def label_from_instance(obj):
            parts = []
            cur = obj
            # roditelj → … → ova (max 3 nivoa)
            chain = []
            seen = set()
            while cur is not None and cur.pk not in seen:
                seen.add(cur.pk)
                chain.append(cur.naziv or f'#{cur.pk}')
                cur = getattr(cur, 'roditelj', None)
            chain.reverse()
            return ' → '.join(chain) if chain else str(obj)

        field.label_from_instance = label_from_instance


class BulkAssignBrandForm(forms.Form):
    brend = forms.ModelChoiceField(
        label='Brend',
        queryset=Brand.objects.order_by('naziv'),
        widget=forms.Select(attrs={'class': 'odoo-select'}),
        empty_label=None,
    )


class BulkAssignTagsForm(forms.Form):
    tagovi = forms.ModelMultipleChoiceField(
        label='Tagovi',
        queryset=Tag.objects.order_by('naziv'),
        widget=forms.CheckboxSelectMultiple,
        required=True,
        help_text='Odabrani tagovi će biti dodani postojećim tagovima artikala (ne zamjenjuju ih).',
    )


class OrderComplaintForm(forms.Form):
    item_id = forms.IntegerField(min_value=1, widget=forms.HiddenInput)
    opis = forms.CharField(
        label='Šta je problem s artiklom?', min_length=5, max_length=5000,
        widget=forms.Textarea(attrs={'rows': 5, 'placeholder': 'Opišite problem s ovim artiklom…'}),
        error_messages={
            'required': 'Upišite opis problema.',
            'min_length': 'Opišite problem u najmanje 5 znakova.',
            'max_length': 'Opis može imati najviše 5000 znakova.',
        },
    )


class SiteSEOSettingsForm(forms.ModelForm):
    class Meta:
        model = SiteSettings
        fields = (
            'seo_title', 'meta_description', 'og_image',
            'seo_organizacija_naziv', 'seo_email', 'seo_grad', 'seo_drzava',
            'seo_facebook_url', 'seo_instagram_url', 'google_site_verification',
            'seo_title_suffix',
        )
        widgets = {'meta_description': forms.Textarea(attrs={'rows': 3})}


class PageSEOSettingsForm(forms.ModelForm):
    class Meta:
        from .models import PageSEO
        model = PageSEO
        fields = ('seo_title', 'meta_description', 'h1_naslov', 'seo_tekst_iznad', 'seo_tekst_ispod')
        widgets = {
            'meta_description': forms.Textarea(attrs={'rows': 3}),
            'seo_tekst_iznad': forms.Textarea(attrs={'rows': 5}),
            'seo_tekst_ispod': forms.Textarea(attrs={'rows': 5}),
        }


class HeroBannerSettingsForm(forms.ModelForm):
    def _clean_banner_image(self, field_name):
        upload = self.cleaned_data.get(field_name)
        if upload and hasattr(upload, 'content_type'):
            from .utils.images import prepare_homepage_banner
            return prepare_homepage_banner(upload)
        return upload

    def clean_hero_slika(self):
        upload = self._clean_banner_image('hero_slika')
        if upload and not getattr(upload, '_committed', False):
            from .models import HeroBanner
            candidate = HeroBanner(settings=self.instance, hero_slika=upload)
            try:
                candidate.clean(include_primary=False)
            except forms.ValidationError as exc:
                raise forms.ValidationError(exc.messages)
            return candidate.hero_slika.file
        return upload

    def clean_hero_slika_mobilna(self):
        upload = self.cleaned_data.get('hero_slika_mobilna')
        if upload and hasattr(upload, 'content_type'):
            from .utils.images import prepare_homepage_banner
            return prepare_homepage_banner(upload, size=(1080, 1350), max_bytes=200_000)
        return upload

    def clean_bestsellers_banner_slika(self):
        return self._clean_banner_image('bestsellers_banner_slika')

    def clean_bestsellers_banner_slika_mobilna(self):
        upload = self.cleaned_data.get('bestsellers_banner_slika_mobilna')
        if upload and hasattr(upload, 'content_type'):
            from .utils.images import prepare_promo_banner
            return prepare_promo_banner(upload, mobile=True)
        return upload

    def clean_promo_new_slika(self):
        upload = self.cleaned_data.get('promo_new_slika')
        if upload and hasattr(upload, 'content_type'):
            from .utils.images import prepare_promo_banner
            return prepare_promo_banner(upload, mobile=False)
        return upload

    def clean_promo_new_slika_mobilna(self):
        upload = self.cleaned_data.get('promo_new_slika_mobilna')
        if upload and hasattr(upload, 'content_type'):
            from .utils.images import prepare_promo_banner
            return prepare_promo_banner(upload, mobile=True)
        return upload

    def clean_promo_sale_slika(self):
        upload = self.cleaned_data.get('promo_sale_slika')
        if upload and hasattr(upload, 'content_type'):
            from .utils.images import prepare_promo_banner
            return prepare_promo_banner(upload, mobile=False)
        return upload

    def clean_promo_sale_slika_mobilna(self):
        upload = self.cleaned_data.get('promo_sale_slika_mobilna')
        if upload and hasattr(upload, 'content_type'):
            from .utils.images import prepare_promo_banner
            return prepare_promo_banner(upload, mobile=True)
        return upload

    class Meta:
        model = SiteSettings
        fields = ('hero_slika', 'hero_link', 'bestsellers_banner_slika', 'bestsellers_banner_link')
        labels = {
            'hero_slika': 'Slika početnog bannera', 'hero_link': 'Link bannera (opcionalno)',
            'bestsellers_banner_slika': 'Slika bannera ispod najprodavanijih proizvoda',
            'bestsellers_banner_link': 'Link bannera (opcionalno)',
        }
        help_texts = {
            'hero_link': 'Klik na sliku otvara ovaj link. Prazno = banner bez linka.',
            'bestsellers_banner_link': 'Klik na sliku otvara ovaj link. Prazno = banner bez linka.',
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name in ('hero_video_mobilni', 'promo_new_video_mobilni', 'promo_sale_video_mobilni',
                     'hero_video_desktop', 'promo_new_video_desktop', 'promo_sale_video_desktop', 'bestsellers_video_desktop'):
            if name in self.fields:
                self.fields[name].widget.attrs['accept'] = 'video/mp4,.mp4'
        if 'hero_link' in self.fields:
            self.fields['hero_link'].required = False
        if 'hero_slika_mobilna' in self.fields:
            self.fields['hero_slika_mobilna'].help_text = 'Preporučeno 1080 × 1350 px (4:5), najviše 200 KB nakon automatske optimizacije. Koristi se samo na telefonu. Ako je prazno, koristi se slika za računar.'
        if 'bestsellers_banner_slika_mobilna' in self.fields:
            self.fields['bestsellers_banner_slika_mobilna'].help_text = 'Samo za telefon. Automatska optimizacija na najviše 60 KB, uz očuvan omjer i dobar kvalitet.'
        for name in ('promo_new_slika_mobilna', 'promo_sale_slika_mobilna'):
            if name in self.fields:
                self.fields[name].help_text = 'Preporučeno 1000 × 625 px (8:5). Koristi se samo na telefonu.'
        for name in ('hero_slika_mobilna', 'bestsellers_banner_slika_mobilna', 'promo_new_slika_mobilna', 'promo_sale_slika_mobilna'):
            if name in self.fields:
                self.fields[name].widget.attrs['accept'] = 'image/jpeg,image/png,image/webp,image/avif'
        for name in ('hero_slika', 'bestsellers_banner_slika'):
            if name not in self.fields:
                continue
            self.fields[name].help_text = '1600 × 600 px, najviše 80 KB nakon obrade. JPG, PNG, WebP ili AVIF. Drugi omjeri se centralno izrezuju; tekst i grafiku pripremi unutar slike.'
            self.fields[name].widget.attrs['accept'] = 'image/jpeg,image/png,image/webp,image/avif'


class HomeProductSectionForm(forms.ModelForm):
    def clean_naziv(self):
        return self.cleaned_data['naziv'].strip().capitalize()

    class Meta:
        from .models import HomeProductSection
        model = HomeProductSection
        fields = ('naziv', 'redoslijed', 'aktivan', 'artikli')
        widgets = {'artikli': forms.CheckboxSelectMultiple()}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from .models import Product
        ids = self.fields['artikli'].widget.value_from_datadict(self.data, self.files, 'artikli') if self.is_bound else (
            self.instance.artikli.values_list('pk', flat=True) if self.instance.pk else []
        )
        ids = [int(value) for value in (ids or []) if str(value).isdigit()]
        self.fields['artikli'].queryset = Product.objects.filter(pk__in=ids).order_by('naziv', 'pk')


class StaffBlogForm(forms.ModelForm):
    class Meta:
        from .models import HomeVlog
        model = HomeVlog
        fields = ('naslov', 'slika', 'kratki_opis', 'sadrzaj', 'objavljeno', 'redoslijed', 'aktivan')
        labels = {'sadrzaj': 'Sadržaj članka', 'slika': 'Slika članka'}
        help_texts = {
            'slika': '800 × 500 px ili 1600 × 1000 px. Motiv postavi u sredinu slike.',
            'naslov': 'Naslov članka i kartice na početnoj stranici.',
        }
        widgets = {
            'kratki_opis': forms.Textarea(attrs={'rows': 2}),
            'sadrzaj': forms.Textarea(attrs={'rows': 12}),
            'objavljeno': forms.DateInput(format='%Y-%m-%d', attrs={'type': 'date'}),
        }


class HomeFeaturedProductsForm(forms.Form):
    artikli = forms.ModelMultipleChoiceField(
        queryset=None, required=False, widget=forms.CheckboxSelectMultiple,
        label='Artikli u izdvojenoj ponudi',
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from .models import Product
        ids = self.data.getlist('artikli') if self.is_bound else self.initial.get('artikli', [])
        self.fields['artikli'].queryset = Product.objects.filter(aktivan=True, pk__in=ids).order_by('naziv', 'pk')

    def clean_artikli(self):
        products = self.cleaned_data['artikli']
        if len(products) > 6:
            raise forms.ValidationError('Odaberite najviše šest artikala.')
        return products


class HomeTimedOfferForm(forms.Form):
    enabled = forms.BooleanField(label='Prikaži ponudu', required=False)
    artikli = forms.ModelMultipleChoiceField(queryset=Product.objects.none(), required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        ids = self.data.getlist('artikli') if self.is_bound else self.initial.get('artikli', ())
        ids = [pk for pk in ids if re.fullmatch(r'[0-9]{1,18}', str(pk))]
        products = Product.objects.filter(pk__in=ids, aktivan=True, sakriven_do_stanja=False).order_by('naziv', 'pk')
        self.fields['artikli'].queryset = products
        self.offer_rows = []
        for product in products:
            name = f'popust_{product.pk}'
            self.fields[name] = forms.DecimalField(
                label=f'Popust za {product.naziv} (%)',
                min_value=Decimal('0.01'), max_value=Decimal('100'), max_digits=5, decimal_places=2,
                widget=forms.TextInput(attrs={
                    'inputmode': 'decimal', 'placeholder': 'Popust (%)',
                    'aria-label': f'Popust za {product.naziv} (%)',
                }),
            )
            self.offer_rows.append((product, self[name]))
        if self.is_bound:
            self.data = self.data.copy()
            for _, field in self.offer_rows:
                self.data[field.html_name] = self.data.get(field.html_name, '').replace(',', '.')

    def clean(self):
        data = super().clean()
        if data.get('enabled') and not data.get('artikli'):
            self.add_error('artikli', 'Odaberite barem jedan artikal.')
        return data


class HomepageProductImageForm(forms.Form):
    slika_pocetna = forms.ImageField(required=False, label='Slika za početnu stranicu')

    def __init__(self, *args, instance, **kwargs):
        self.instance = instance
        kwargs.setdefault('initial', {'slika_pocetna': instance.slika_pocetna})
        super().__init__(*args, **kwargs)

    def save(self, commit=True):
        self.instance.slika_pocetna = self.cleaned_data['slika_pocetna'] or ''
        if commit:
            self.instance.save(update_fields=['slika_pocetna'])
        return self.instance


class HomeMobileVideoForm(forms.ModelForm):
    class Meta:
        model = SiteSettings
        fields = ('home_mobile_video', 'home_mobile_video_link', 'home_mobile_video_2', 'home_mobile_video_2_link')
        widgets = {name: forms.ClearableFileInput(attrs={'accept': 'video/mp4,.mp4'})
                   for name in ('home_mobile_video', 'home_mobile_video_2')}


class HomepageSlideForm(forms.ModelForm):
    class Meta:
        from .models import HeroBanner
        model = HeroBanner
        fields = ('hero_slika', 'hero_slika_mobilna', 'hero_link', 'redoslijed', 'aktivan')
        labels = {'hero_slika': 'Slika za računar', 'hero_link': 'Link bannera (opcionalno)'}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['hero_slika'].required = True
        self.fields['hero_slika'].help_text = 'Slika za računar: 1600 × 600 px, do 80 KB nakon obrade.'

        self.fields['hero_slika_mobilna'].help_text = 'Slika za telefon: 1080 × 1350 px. Ako je ne dodaš, koristi se slika za računar.'


from django.contrib.auth.forms import PasswordResetForm as _DjangoPasswordResetForm, SetPasswordForm as _DjangoSetPasswordForm


class StorefrontPasswordResetForm(_DjangoPasswordResetForm):
    """Obnova lozinke radi i za nalog čiji email još nije potvrđen."""

    def get_users(self, email):
        yield from super().get_users(email)
        from .account_verification import find_unverified_signup
        unverified = find_unverified_signup(email)
        if unverified is not None:
            yield unverified


class StorefrontSetPasswordForm(_DjangoSetPasswordForm):
    """Nova lozinka preko linka iz emaila ujedno potvrđuje email (aktivira nalog)."""

    def save(self, commit=True):
        from .account_verification import activate_verified_account, is_unverified_signup
        was_unverified = is_unverified_signup(self.user)
        user = super().save(commit=commit)
        if commit and was_unverified:
            activate_verified_account(user)
        return user
