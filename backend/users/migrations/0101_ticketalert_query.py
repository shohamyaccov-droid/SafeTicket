from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('users', '0100_order_refunded_status_dispute_open'),
    ]

    operations = [
        migrations.AddField(
            model_name='ticketalert',
            name='query',
            field=models.CharField(
                blank=True,
                default='',
                help_text='Free-text search (no artist/event): notify when a new event name/artist contains it',
                max_length=120,
            ),
        ),
        migrations.AddConstraint(
            model_name='ticketalert',
            constraint=models.UniqueConstraint(
                condition=models.Q(('artist__isnull', True), ('event__isnull', True), models.Q(('query', ''), _negated=True)),
                fields=('email', 'query'),
                name='unique_ticket_alert_query_email',
            ),
        ),
    ]
