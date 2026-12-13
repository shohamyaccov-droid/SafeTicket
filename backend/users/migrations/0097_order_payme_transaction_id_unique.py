from django.db import migrations, models


class Migration(migrations.Migration):
    """
    One PayMe sale id may belong to at most one order (NULL / '' excluded).

    Run `python manage.py check_duplicate_payme_ids` against production BEFORE
    deploying: if duplicates exist this migration fails. This migration does not
    modify any existing data.
    """

    dependencies = [
        ('users', '0096_email_verified_default_and_unique'),
    ]

    operations = [
        migrations.AddConstraint(
            model_name='order',
            constraint=models.UniqueConstraint(
                condition=models.Q(('payme_transaction_id__isnull', False), models.Q(('payme_transaction_id', ''), _negated=True)),
                fields=('payme_transaction_id',),
                name='uniq_order_payme_transaction_id_nonempty',
            ),
        ),
    ]
