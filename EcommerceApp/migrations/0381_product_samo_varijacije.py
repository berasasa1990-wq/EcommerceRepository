from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('EcommerceApp', '0380_productvariation_source_product'),
    ]

    operations = [
        migrations.AddField(
            model_name='product',
            name='samo_varijacije',
            field=models.BooleanField(default=False, verbose_name='Prodaju se samo varijacije'),
        ),
    ]
