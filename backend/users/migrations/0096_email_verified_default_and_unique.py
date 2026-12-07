"""New accounts start unverified. Add a case-insensitive email unique index only when safe."""

from django.db import migrations, models
from django.db.models import Count, Q
from django.db.models.functions import Lower


def _duplicate_emails(user_model):
    return (
        user_model.objects.exclude(email__isnull=True)
        .exclude(email='')
        .annotate(_email_key=Lower('email'))
        .values('_email_key')
        .annotate(_n=Count('id'))
        .filter(_n__gt=1)
    )


def add_email_unique_if_safe(apps, schema_editor):
    """Skip the index when production already has case-insensitive duplicates."""
    User = apps.get_model('users', 'User')
    dupes = list(_duplicate_emails(User)[:20])
    if dupes:
        print(
            'SKIP users_user_email_ci_uniq: case-insensitive duplicate emails exist '
            f'({len(dupes)} group(s) shown). Registration still rejects new duplicates.'
        )
        return
    constraint = models.UniqueConstraint(
        Lower('email'),
        condition=Q(email__gt=''),
        name='users_user_email_ci_uniq',
    )
    schema_editor.add_constraint(User, constraint)


def drop_email_unique(apps, schema_editor):
    User = apps.get_model('users', 'User')
    constraint = models.UniqueConstraint(
        Lower('email'),
        condition=Q(email__gt=''),
        name='users_user_email_ci_uniq',
    )
    try:
        schema_editor.remove_constraint(User, constraint)
    except Exception:
        return


class Migration(migrations.Migration):

    dependencies = [
        ('users', '0095_order_review_request_sent_at'),
    ]

    operations = [
        migrations.AlterField(
            model_name='user',
            name='is_email_verified',
            field=models.BooleanField(
                default=False,
                help_text='True only after the user proves they own this email. Existing rows are not rewritten.',
            ),
        ),
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.AddConstraint(
                    model_name='user',
                    constraint=models.UniqueConstraint(
                        Lower('email'),
                        condition=Q(email__gt=''),
                        name='users_user_email_ci_uniq',
                    ),
                ),
            ],
            database_operations=[
                migrations.RunPython(add_email_unique_if_safe, drop_email_unique),
            ],
        ),
    ]
