from django.db import migrations


PAIS_VENUE_NAMES = (
    'פיס ארנה ירושלים',
    'פיס ארנה',
    'Pais Arena',
    'Pais Arena Jerusalem',
)

PAIS_SECTION_NAMES = [
    f'{number} תחתון' for number in range(1, 13)
] + [
    f'{number} עליון' for number in range(1, 13)
]

BAD_PAIS_SECTION_NAMES = {
    *[str(number) for number in range(101, 123)],
    *[str(number) for number in range(301, 331)],
}


def fix_pais_arena_sections(apps, schema_editor):
    Venue = apps.get_model('users', 'Venue')
    VenueSection = apps.get_model('users', 'VenueSection')
    Ticket = apps.get_model('users', 'Ticket')

    venues = Venue.objects.filter(name__in=PAIS_VENUE_NAMES)
    for venue in venues:
        for section_name in PAIS_SECTION_NAMES:
            VenueSection.objects.get_or_create(venue=venue, name=section_name)
        stale = VenueSection.objects.filter(venue=venue, name__in=BAD_PAIS_SECTION_NAMES)
        for section in stale:
            for ticket in Ticket.objects.filter(venue_section=section):
                if not (ticket.custom_section_text or '').strip():
                    ticket.custom_section_text = section.name
                    ticket.save(update_fields=['custom_section_text'])
            section.delete()


def noop_reverse(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('users', '0093_marketing_audit_and_ordering_priority'),
    ]

    operations = [
        migrations.RunPython(fix_pais_arena_sections, noop_reverse),
    ]
