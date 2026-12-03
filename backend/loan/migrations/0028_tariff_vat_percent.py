from decimal import Decimal
from django.core.validators import MinValueValidator, MaxValueValidator
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('loan', '0027_alter_democreditassessment_scoring_policy_version')]
    operations = [
        migrations.AddField(
            model_name='electricitytariff', name='vat_percent',
            field=models.DecimalField(max_digits=5, decimal_places=2, default=Decimal('18.00'),
                validators=[MinValueValidator(Decimal('0')), MaxValueValidator(Decimal('100'))],
                help_text='VAT percentage applied to energy plus service charge; 0 means no VAT.'),
        ),
        migrations.AddConstraint(
            model_name='electricitytariff',
            constraint=models.CheckConstraint(condition=models.Q(vat_percent__gte=0, vat_percent__lte=100), name='tariff_vat_percent_range'),
        ),
    ]
