from django.db import migrations


def ukloni_20(apps, schema_editor):
    MojKlubPostavke = apps.get_model('EcommerceApp', 'MojKlubPostavke')
    for row in MojKlubPostavke.objects.all():
        kuponi = [k for k in (row.kuponi or []) if int(k.get('percent', 0)) != 20]
        if kuponi != row.kuponi:
            row.kuponi = kuponi
            row.save(update_fields=['kuponi'])


class Migration(migrations.Migration):
    dependencies = [
        ('EcommerceApp', '0372_moj_klub_plus_besplatna_dostava'),
    ]

    operations = [
        migrations.RunPython(ukloni_20, migrations.RunPython.noop),
    ]
