import django.db.models.deletion
from django.db import migrations, models


def link_variants_by_sku(apps, schema_editor):
    Product = apps.get_model('EcommerceApp', 'Product')
    ProductVariation = apps.get_model('EcommerceApp', 'ProductVariation')
    db = schema_editor.connection.alias
    source = Product.objects.using(db).filter(
        sifra=models.OuterRef('sifra'), obrisan_at__isnull=True,
    ).exclude(pk=models.OuterRef('artikal_id')).values('pk')[:1]
    ProductVariation.objects.using(db).filter(sifra__isnull=False).exclude(sifra='').filter(
        models.Exists(source),
    ).update(source_product_id=models.Subquery(source))


class Migration(migrations.Migration):
    dependencies = [
        ('EcommerceApp', '0379_preserve_coupons_on_plus_offer_deletion'),
    ]

    operations = [
        migrations.AddField(
            model_name='productvariation',
            name='source_product',
            field=models.ForeignKey(
                'EcommerceApp.product', on_delete=django.db.models.deletion.SET_NULL,
                null=True, blank=True, related_name='+',
            ),
        ),
        migrations.RunPython(link_variants_by_sku, migrations.RunPython.noop),
    ]
