from django.db import migrations


def kartice_za_sve_korisnike(apps, schema_editor):
    """Prelazak na Moj Klub: svaki registrovan korisnik s potvrđenim emailom postaje član."""
    from django.contrib.auth import get_user_model

    from EcommerceApp.loyalty import kreiraj_loyalty_karticu

    User = get_user_model()
    for user in User.objects.filter(is_active=True, loyalty_kartica__isnull=True).iterator():
        kreiraj_loyalty_karticu(user)


class Migration(migrations.Migration):

    dependencies = [
        ('EcommerceApp', '0365_moj_klub_postavke_ponude_rodjendan'),
    ]

    operations = [
        migrations.RunPython(kartice_za_sve_korisnike, migrations.RunPython.noop),
    ]
