from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('users', '0097_order_payme_transaction_id_unique'),
    ]

    operations = [
        migrations.AddField(
            model_name='order',
            name='payment_deadline',
            field=models.DateTimeField(
                blank=True,
                db_index=True,
                help_text='Server-authoritative end of the payment window; set once at checkout, never extended.',
                null=True,
            ),
        ),
        migrations.AddField(
            model_name='order',
            name='needs_refund_at',
            field=models.DateTimeField(
                blank=True,
                help_text='When a late successful payment was recorded without available tickets.',
                null=True,
            ),
        ),
        migrations.AddField(
            model_name='order',
            name='needs_refund_reason',
            field=models.CharField(
                blank=True,
                default='',
                help_text='Why a refund is needed (includes PayMe sale id and amount).',
                max_length=255,
            ),
        ),
        migrations.AlterField(
            model_name='order',
            name='status',
            field=models.CharField(
                choices=[
                    ('pending', 'Pending'),
                    ('pending_payment', 'Pending payment'),
                    ('paid', 'Paid'),
                    ('completed', 'Completed'),
                    ('cancelled', 'Cancelled'),
                    ('needs_refund', 'Needs refund'),
                ],
                default='pending',
                max_length=20,
            ),
        ),
    ]
