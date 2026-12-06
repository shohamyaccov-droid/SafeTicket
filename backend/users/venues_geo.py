"""Venue slugs shared by IndexNow and GEO landing URLs. Aliases match listing text."""

VENUES = (
    {
        'slug': 'pais-arena-jerusalem',
        'name': 'פיס ארנה ירושלים',
        'aliases': ('פיס ארנה', 'pais arena'),
    },
    {
        'slug': 'menora-mivtachim',
        'name': 'היכל מנורה מבטחים תל אביב',
        'aliases': ('מנורה מבטחים', 'היכל מנורה', 'menora'),
    },
    {
        'slug': 'park-hayarkon',
        'name': 'פארק הירקון',
        'aliases': ('פארק הירקון', 'גני יהושע', 'hayarkon'),
    },
    {
        'slug': 'caesarea-amphitheater',
        'name': 'אמפי קיסריה',
        'aliases': ('אמפי קיסריה', 'קיסריה', 'caesarea'),
    },
    {
        'slug': 'bloomfield-stadium',
        'name': 'אצטדיון בלומפילד',
        'aliases': ('בלומפילד', 'bloomfield'),
    },
    {
        'slug': 'live-park-rishon',
        'name': 'לייב פארק ראשון לציון',
        'aliases': ('לייב פארק', 'live park'),
    },
)


def venue_paths():
    return [f'/venues/{venue["slug"]}' for venue in VENUES]


def venue_slug_for_event(event) -> str:
    place = getattr(event, 'venue_place', None)
    blob = ' '.join(
        part
        for part in (
            getattr(event, 'venue', '') or '',
            getattr(place, 'name', '') or '',
            getattr(event, 'city', '') or '',
            getattr(event, 'name', '') or '',
        )
        if part
    ).lower()
    for venue in VENUES:
        if any(alias.lower() in blob for alias in venue['aliases']):
            return venue['slug']
    return ''
