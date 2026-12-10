from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('EcommerceApp', '0381_product_samo_varijacije'),
    ]

    operations = [
        migrations.AddField(
            model_name='product',
            name='velicina',
            field=models.CharField(
                blank=True, default='', max_length=30, verbose_name='Broj/Veličina',
                help_text='Prikazuje se ispod slike kad je artikal varijacija drugog artikla.',
            ),
        ),
    ]
