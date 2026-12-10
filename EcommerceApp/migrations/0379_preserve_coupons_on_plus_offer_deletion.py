import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('EcommerceApp', '0378_plus_ponuda_artikal'),
    ]

    operations = [
        migrations.AlterField(
            model_name='coupon',
            name='club_offer',
            field=models.ForeignKey(
                'EcommerceApp.mojklubplusponuda', null=True, blank=True, editable=False,
                on_delete=django.db.models.deletion.SET_NULL, related_name='kuponi',
            ),
        ),
    ]
