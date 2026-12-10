from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('EcommerceApp', '0382_product_velicina'),
    ]

    operations = [
        migrations.AddField(
            model_name='productvariation',
            name='velicina',
            field=models.CharField(
                blank=True, default='', max_length=30, verbose_name='Broj/Veličina',
                help_text='Prikazuje se ispod slike varijacije. Prazno = veličina izvornog artikla.',
            ),
        ),
    ]
