from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("users", "0099_order_payme_previous_sale_ids"),
    ]

    operations = [
        migrations.AddField(
            model_name="order",
            name="dispute_open",
            field=models.BooleanField(
                db_index=True,
                default=False,
                help_text="Open buyer/seller dispute: seller payout release is blocked until staff clears this.",
            ),
        ),
        migrations.AlterField(
            model_name="order",
            name="status",
            field=models.CharField(
                choices=[
                    ("pending", "Pending"),
                    ("pending_payment", "Pending payment"),
                    ("paid", "Paid"),
                    ("completed", "Completed"),
                    ("cancelled", "Cancelled"),
                    ("needs_refund", "Needs refund"),
                    ("refunded", "Refunded"),
                ],
                default="pending",
                max_length=20,
            ),
        ),
    ]
