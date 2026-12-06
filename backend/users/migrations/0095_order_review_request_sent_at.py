from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('users', '0094_fix_pais_arena_sections'),
    ]

    operations = [
        migrations.AddField(
            model_name='order',
            name='review_request_sent_at',
            field=models.DateTimeField(
                blank=True,
                help_text='When the buyer post-event review email was sent. Null means not sent.',
                null=True,
            ),
        ),
        migrations.AddField(
            model_name='order',
            name='seller_review_request_sent_at',
            field=models.DateTimeField(
                blank=True,
                help_text='When the seller post-event review email was sent. Null means not sent.',
                null=True,
            ),
        ),
    ]
