from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('users', '0098_order_payment_deadline_needs_refund'),
    ]

    operations = [
        migrations.AddField(
            model_name='order',
            name='payme_previous_sale_ids',
            field=models.JSONField(
                blank=True,
                default=None,
                help_text='Earlier PayMe sale ids of THIS order (re-init creates a new sale). Exact-match binding only.',
                null=True,
            ),
        ),
    ]
