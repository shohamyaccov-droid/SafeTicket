"""
Programmatic SEO helpers for Event and Artist pages (Schema.org Event / MusicGroup).

Architecture note (decoupled React SPA + Django API):
- Pure client-side Helmet is NOT enough for reliable indexing: Googlebot can render JS
  (delayed), but social crawlers and many AI bots do not. JSON-LD / meta must appear
  in the *initial* HTML when possible.
- This module builds title/description/canonical/JSON-LD once on the server.
- Consumers: EventSerializer, ArtistDetailSerializer, Django spa_index_view injection,
  frontend seo-server.mjs (serves injected HTML for /event/* and /artist/*).
"""
from __future__ import annotations

import json
import re
import time
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, Optional

from django.conf import settings
from django.db.models import Case, Count, IntegerField, Max, Min, Q, Sum, Value, When
from django.utils import timezone
from django.utils.text import slugify


_STAGING_WEB_HOST = 'safeticket-web.onrender.com'
_PUBLIC_SITE_DEFAULT = 'https://www.tradetix.co.il'
DEFAULT_SITE_TITLE = 'TradeTix - זירת מסחר בטוחה למכירת כרטיסים יד שנייה'
DEFAULT_SITE_DESCRIPTION = (
    'טריידטיקס (TradeTix) — זירת מסחר בטוחה בישראל לקנייה ומכירת כרטיסים יד שנייה. '
    'תשלום מאובטח והגנה על הכסף.'
)
_SITEMAP_CACHE: dict[str, Any] = {'at': 0.0, 'xml': ''}
_SPA_INDEX_CACHE: dict[str, Any] = {'mtime': None, 'html': ''}


def frontend_origin() -> str:
    """
    Public site origin for canonical URLs, Open Graph, JSON-LD, and sitemaps.

    Never emit the Render staging hostname — Google Search Console must see
    https://www.tradetix.co.il even if FRONTEND_ORIGIN is still set to onrender.com.
    """
    for raw in (
        getattr(settings, 'PUBLIC_SITE_ORIGIN', None),
        getattr(settings, 'FRONTEND_ORIGIN', None),
    ):
        origin = str(raw or '').strip().rstrip('/')
        if not origin:
            continue
        if _STAGING_WEB_HOST in origin.lower():
            continue
        return origin
    return _PUBLIC_SITE_DEFAULT


def api_public_origin() -> str:
    origin = getattr(settings, 'API_PUBLIC_ORIGIN', None) or ''
    if not origin:
        origin = getattr(settings, 'FRONTEND_ORIGIN', '') or 'https://safeticket-api.onrender.com'
    return str(origin).rstrip('/')


def event_path(slug_or_id: str) -> str:
    return f'/event/{slug_or_id}'


def event_public_slug(event) -> str:
    return (getattr(event, 'slug', None) or '').strip() or str(getattr(event, 'pk', '') or '')


def event_canonical_url(event) -> str:
    key = event_public_slug(event) or str(event.pk)
    return f'{frontend_origin()}{event_path(key)}'


def build_breadcrumb_json_ld(items: list[tuple[str, str]]) -> dict[str, Any]:
    """Schema.org BreadcrumbList. items are (name, path_or_url)."""
    origin = frontend_origin()
    elements = []
    for index, (name, path) in enumerate(items, start=1):
        loc = path if str(path).startswith('http') else f'{origin}{path}'
        elements.append(
            {
                '@type': 'ListItem',
                'position': index,
                'name': (name or '').strip() or path,
                'item': loc,
            }
        )
    return {
        '@context': 'https://schema.org',
        '@type': 'BreadcrumbList',
        'itemListElement': elements,
    }


def normalize_event_identifier(identifier: str) -> str:
    from urllib.parse import unquote

    return unquote((identifier or '').strip())


def event_legacy_redirect_path(identifier: str, event) -> Optional[str]:
    """Return /event/<ascii-slug> when the request used an id or old Hebrew slug."""
    key = normalize_event_identifier(identifier)
    canonical = event_public_slug(event)
    if not key or not canonical or key == canonical:
        return None
    return event_path(canonical)


def artist_path(slug_or_id: str) -> str:
    return f'/artist/{slug_or_id}'


def artist_canonical_url(artist) -> str:
    key = (getattr(artist, 'slug', None) or '').strip() or str(artist.pk)
    return f'{frontend_origin()}{artist_path(key)}'


def _strip_html(text: str) -> str:
    return re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', '', text or '')).strip()


def _ascii_slug_token(value: str) -> str:
    return (slugify(value or '', allow_unicode=False) or '').strip('-')


def _event_date_stamp(event) -> str:
    dt = getattr(event, 'date', None)
    if not dt:
        return ''
    try:
        local = timezone.localtime(dt) if timezone.is_aware(dt) else dt
        return local.strftime('%Y-%m-%d')
    except Exception:
        return ''


def build_event_slug_base(event) -> str:
    """ASCII URL slug: related artist's English slug + event date (e.g. itay-levi-2026-08-29)."""
    artist_token = ''
    artist = None
    if getattr(event, 'artist_id', None):
        try:
            artist = getattr(event, 'artist', None)
        except Exception:
            artist = None
    if artist is not None:
        artist_token = _ascii_slug_token(build_artist_slug_base(artist))
        if not artist_token:
            artist_token = _ascii_slug_token(getattr(artist, 'slug', None) or '')
    if not artist_token:
        artist_token = _ascii_slug_token(getattr(event, 'name', None) or '') or 'event'
    stamp = _event_date_stamp(event)
    raw = f'{artist_token}-{stamp}' if stamp else artist_token
    base = _ascii_slug_token(raw) or artist_token
    if not base:
        base = f'event-{getattr(event, "pk", None) or "new"}'
    return base[:180]


def apply_event_ascii_slug(event) -> str:
    """Set event.slug to the ASCII artist-date form; keep the previous slug on legacy_slug."""
    desired = ensure_unique_event_slug(event, build_event_slug_base(event))
    current = (getattr(event, 'slug', None) or '').strip()
    if current and current != desired and not (getattr(event, 'legacy_slug', None) or '').strip():
        event.legacy_slug = current
    event.slug = desired
    return desired


def ensure_unique_event_slug(event, base: Optional[str] = None) -> str:
    from users.models import Event

    candidate = (base or build_event_slug_base(event)).strip('-')[:180] or f'event-{event.pk or "x"}'
    qs = Event.objects.all()
    if event.pk:
        qs = qs.exclude(pk=event.pk)
    if not qs.filter(slug=candidate).exists():
        return candidate
    suffix = event.pk or Event.objects.order_by('-pk').values_list('pk', flat=True).first() or 1
    unique = f'{candidate}-{suffix}'[:200]
    n = 2
    while qs.filter(slug=unique).exists():
        unique = f'{candidate}-{suffix}-{n}'[:200]
        n += 1
    return unique


# ASCII slugs for high-volume Hebrew headliners (e.g. /artist/eyal-golan).
ARTIST_SLUG_ALIASES = {
    'אייל גולן': 'eyal-golan',
    'eyal golan': 'eyal-golan',
    'עומר אדם': 'omer-adam',
    'omer adam': 'omer-adam',
    'איתי לוי': 'itay-levi',
    'itay levi': 'itay-levi',
    'עדן חסון': 'eden-hason',
    'eden hason': 'eden-hason',
    'עודיה': 'odeya',
    'אודיה': 'odeya',
    'odeya': 'odeya',
    'שלמה ארצי': 'shlomo-artzi',
    'shlomo artzi': 'shlomo-artzi',
    'נועה קירל': 'noa-kirel',
    'noa kirel': 'noa-kirel',
    'פאר טסי': 'peer-tasi',
    'peer tasi': 'peer-tasi',
    'טונה': 'tuna',
    'tuna': 'tuna',
    'עדן בן זקן': 'eden-ben-zaken',
    'eden ben zaken': 'eden-ben-zaken',
    'מאירים בסליחות': 'meirim-bslichot',
    'meirim bslichot': 'meirim-bslichot',
    # Winter 2026-27 catalog (add_winter_2027_events).
    'אביתר בנאי': 'eviatar-banai',
    'אושר כהן': 'osher-cohen',
    'עמיר בניון': 'amir-benayoun',
    'אריאל זילבר': 'ariel-zilber',
    'אופק אדנק': 'ofek-adanek',
    'אביב גפן': 'aviv-geffen',
    'ישי ריבו': 'ishay-ribo',
    'מירי מסיקה': 'miri-mesika',
    'עופר לוי': 'ofer-levi',
    'אהוד בנאי': 'ehud-banai',
    'אגם בוחבוט': 'agam-buhbut',
    'מוניקה סקס': 'monica-sex',
    'גידי גוב': 'gidi-gov',
    'עילי בוטנר': 'ilay-botner',
    'הפרויקט של רביבו': 'haproyekt-shel-revivo',
    'מושיק עפיה': 'moshik-afia',
    'יובל דיין': 'yuval-dayan',
    'בניה ברבי': 'benaia-barabi',
    'מאור כהן': 'maor-cohen',
    'עידן רייכל': 'idan-raichel',
    'דני סנדרסון': 'danny-sanderson',
    'רביד פלוטניק': 'ravid-plotnik',
    'מור': 'mor-singer',
    'פול טראנק': 'paul-trunk',
    'נועם בתן': 'noam-betan',
    'אזיליה בנקס': 'azealia-banks',
    'היסטריה': 'hysteria',
}


def _normalize_artist_name(name: str) -> str:
    return re.sub(r'\s+', ' ', (name or '').strip()).lower()


def build_artist_slug_base(artist) -> str:
    """Prefer latin SEO slugs (eyal-golan); fall back to unicode slugify."""
    name = (getattr(artist, 'name', None) or '').strip()
    alias = ARTIST_SLUG_ALIASES.get(_normalize_artist_name(name))
    if alias:
        return alias[:180]
    ascii_slug = slugify(name, allow_unicode=False)
    if ascii_slug:
        return ascii_slug[:180]
    uni = slugify(name, allow_unicode=True)
    if uni:
        return uni[:180]
    return f'artist-{getattr(artist, "pk", None) or "new"}'


def ensure_unique_artist_slug(artist, base: Optional[str] = None) -> str:
    from users.models import Artist

    candidate = (base or build_artist_slug_base(artist)).strip('-')[:180] or f'artist-{artist.pk or "x"}'
    qs = Artist.objects.all()
    if artist.pk:
        qs = qs.exclude(pk=artist.pk)
    if not qs.filter(slug=candidate).exists():
        return candidate
    suffix = artist.pk or Artist.objects.order_by('-pk').values_list('pk', flat=True).first() or 1
    unique = f'{candidate}-{suffix}'[:200]
    n = 2
    while qs.filter(slug=unique).exists():
        unique = f'{candidate}-{suffix}-{n}'[:200]
        n += 1
    return unique


def iso_datetime(dt) -> Optional[str]:
    if not dt:
        return None
    if timezone.is_naive(dt):
        dt = timezone.make_aware(dt, timezone.get_current_timezone())
    return timezone.localtime(dt).isoformat()


def _active_ticket_price_stats(event) -> dict[str, Any]:
    from users.models import Ticket

    agg = Ticket.objects.filter(
        event=event,
        status='active',
        available_quantity__gt=0,
    ).aggregate(
        low=Min('asking_price'),
        high=Max('asking_price'),
        count=Sum('available_quantity'),
    )
    return {
        'low': agg.get('low'),
        'high': agg.get('high'),
        'count': int(agg.get('count') or 0),
    }


SEO_TITLE_MAX = 65


def _event_venue_name(event) -> str:
    try:
        return (event.venue_display_name() or '').strip()
    except Exception:
        return (getattr(event, 'venue', None) or '').strip()


def _event_date_label(event) -> str:
    """DD.MM.YYYY in the site timezone, or '' when the event has no date."""
    dt = getattr(event, 'date', None)
    if not dt:
        return ''
    try:
        if timezone.is_naive(dt):
            dt = timezone.make_aware(dt, timezone.get_current_timezone())
        return timezone.localtime(dt).strftime('%d.%m.%Y')
    except Exception:
        return ''


def build_seo_title(event) -> str:
    """
    SERP title: כרטיסים ל<artist> ב<venue>, <city> | DD.MM.YYYY - TradeTix

    Kept under ~65 chars: the venue is dropped first, then the subject is trimmed.
    """
    artist_name = ''
    if getattr(event, 'artist_id', None) and getattr(event, 'artist', None):
        artist_name = (event.artist.name or '').strip()
    name = (event.name or '').strip()
    subject = _strip_html(artist_name or name or 'אירוע')
    venue = _strip_html(_event_venue_name(event))
    city = _strip_html((event.city or '').strip())
    date_label = _event_date_label(event)
    suffix = (f' | {date_label}' if date_label else '') + ' - TradeTix'

    def compose(subj: str, place: str) -> str:
        return f'כרטיסים ל{subj}' + (f' ב{place}' if place else '') + suffix

    places = []
    if venue and city and city not in venue:
        places.append(f'{venue}, {city}')
    elif venue:
        places.append(venue)
    if city:
        places.append(city)
    places.append('')
    for place in places:
        title = compose(subject, place)
        if len(title) <= SEO_TITLE_MAX:
            return title
    # Even "כרטיסים ל<subject>[ ב<city>] | date - TradeTix" is too long: trim the subject.
    place = city
    room = SEO_TITLE_MAX - len(compose('', place)) - 1
    if room < 8:
        place = ''
        room = SEO_TITLE_MAX - len(compose('', place)) - 1
    trimmed = subject[: max(room, 1)].rstrip() + '…'
    return compose(trimmed, place)


def build_seo_description(event, *, low_price: Any = None, currency: str = 'ILS') -> str:
    name = (event.name or '').strip() or 'אירוע'
    venue = _event_venue_name(event)
    city = (event.city or '').strip()
    place = ', '.join(p for p in (venue, city) if p and not (p == city and city in venue))
    date_label = _event_date_label(event)
    date_bit = f' ב-{date_label}' if date_label else ''
    price_bit = ''
    if low_price is not None:
        try:
            amount = Decimal(str(low_price))
            symbol = '₪' if (currency or 'ILS').upper() == 'ILS' else f'{currency} '
            price_bit = f' החל מ-{symbol}{amount:.0f}.'
        except Exception:
            price_bit = ''
    where = f' ב-{place}' if place else ''
    return _strip_html(
        f'כרטיסים ל-{name}{where}{date_bit}.{price_bit} '
        f'קנייה ומכירה בטוחה ב-TradeTix: תשלום מאובטח והכסף מוחזק עד אחרי האירוע.'
    )[:160]


def event_status_schema(event) -> str:
    status = (getattr(event, 'status', None) or '').strip()
    mapping = {
        'בוטל': 'https://schema.org/EventCancelled',
        'נדחה': 'https://schema.org/EventPostponed',
        'סולד אאוט': 'https://schema.org/EventScheduled',
        'פעיל': 'https://schema.org/EventScheduled',
    }
    return mapping.get(status, 'https://schema.org/EventScheduled')


def _ticket_offer_nodes(event, *, canonical: str, currency: str) -> list[dict[str, Any]]:
    from users.models import Ticket

    rows = list(
        Ticket.objects.filter(
            event=event,
            status='active',
            available_quantity__gt=0,
        )
        .order_by('asking_price', 'id')[:20]
    )
    nodes = []
    for ticket in rows:
        try:
            price = str(Decimal(str(ticket.asking_price)).quantize(Decimal('0.01')))
        except Exception:
            continue
        nodes.append(
            {
                '@type': 'Offer',
                'url': canonical,
                'price': price,
                'priceCurrency': currency,
                'availability': 'https://schema.org/InStock',
            }
        )
    return nodes


def default_og_image_url() -> str:
    return f'{frontend_origin()}/og-share.png?v=2'


def _absolute_image_url(url: Optional[str]) -> Optional[str]:
    """Only absolute http(s) URLs are usable in JSON-LD / og:image."""
    if not url:
        return None
    s = str(url).strip()
    if s.startswith('//'):
        return f'https:{s}'
    if s.startswith('https://') or s.startswith('http://'):
        return s
    if s.startswith('/'):
        # Media served by the API host (local storage) — never the SPA host.
        return f'{api_public_origin()}{s}'
    return None


def _fieldfile_image_url(fieldfile, *, request=None) -> Optional[str]:
    """
    Absolute URL for an uploaded image. Uses the serializer resolver (Cloudinary-aware);
    without a request (seo-server / sitemap paths) a relative storage URL is anchored on
    the API origin instead of being dropped.
    """
    if not fieldfile or not getattr(fieldfile, 'name', None):
        return None
    try:
        from users.serializers import resolved_image_url

        url = _absolute_image_url(resolved_image_url(request, fieldfile))
        if url:
            return url
    except Exception:
        pass
    try:
        return _absolute_image_url(fieldfile.url)
    except Exception:
        return None


def _artist_image_fields(artist) -> list:
    if not artist:
        return []
    return [getattr(artist, attr, None) for attr in ('cover_image', 'image')]


def event_image_url(event, *, request=None) -> str:
    """Event image, else its artist's cover/image, else the generic share card."""
    fields = [getattr(event, 'image', None)] + _artist_image_fields(getattr(event, 'artist', None))
    for ff in fields:
        url = _fieldfile_image_url(ff, request=request)
        if url:
            return url
    return default_og_image_url()


def artist_image_url(artist, *, request=None) -> str:
    for ff in _artist_image_fields(artist):
        url = _fieldfile_image_url(ff, request=request)
        if url:
            return url
    return default_og_image_url()


def build_event_json_ld(event, *, request=None) -> dict[str, Any]:
    """
    Google Event rich-result compatible JSON-LD with nested AggregateOffer when tickets exist.
    Required: name, startDate, location.
    """
    from users.currency import iso4217_for_country

    currency = iso4217_for_country(getattr(event, 'country', None)) or 'ILS'
    stats = _active_ticket_price_stats(event)
    low, high, offer_count = stats['low'], stats['high'], stats['count']
    canonical = event_canonical_url(event)
    image_url = event_image_url(event, request=request)

    venue_name = _event_venue_name(event)
    city = (event.city or '').strip()
    country = (getattr(event, 'country', None) or 'IL').upper()

    location: dict[str, Any] = {
        '@type': 'Place',
        'name': venue_name or city or 'Israel',
        'address': {
            '@type': 'PostalAddress',
            'addressLocality': city or venue_name or '',
            'addressCountry': country,
        },
    }

    # No listings → no offers at all (Google flags availability/price without an Offer).
    # With listings, our resale inventory is purchasable even if the primary sale sold out.
    offers: dict[str, Any] | None = None
    if low is not None and offer_count > 0:
        offer_nodes = _ticket_offer_nodes(event, canonical=canonical, currency=currency)
        offers = {
            '@type': 'AggregateOffer',
            'url': canonical,
            'priceCurrency': currency,
            'lowPrice': str(Decimal(str(low)).quantize(Decimal('0.01'))),
            'highPrice': str(Decimal(str(high if high is not None else low)).quantize(Decimal('0.01'))),
            'offerCount': str(offer_count),
            'availability': 'https://schema.org/InStock',
            'validFrom': iso_datetime(getattr(event, 'created_at', None) or timezone.now()),
        }
        if offer_nodes:
            offers['offers'] = offer_nodes
        if len(offer_nodes) == 1:
            offers = offer_nodes[0]

    data: dict[str, Any] = {
        '@context': 'https://schema.org',
        '@type': 'Event',
        'name': (event.name or '').strip() or 'Event',
        'startDate': iso_datetime(event.date),
        'eventAttendanceMode': 'https://schema.org/OfflineEventAttendanceMode',
        'eventStatus': event_status_schema(event),
        'location': location,
        'image': [image_url] if image_url else [],
        'description': build_seo_description(event, low_price=low, currency=currency),
        'url': canonical,
    }
    if offers:
        data['offers'] = offers
    if getattr(event, 'ends_at', None):
        data['endDate'] = iso_datetime(event.ends_at)
    if getattr(event, 'artist_id', None) and getattr(event, 'artist', None) and event.artist.name:
        data['performer'] = {
            '@type': 'PerformingGroup',
            'name': event.artist.name,
        }
    return data


def build_event_seo_payload(event, *, request=None) -> dict[str, Any]:
    from users.currency import iso4217_for_country

    currency = iso4217_for_country(getattr(event, 'country', None)) or 'ILS'
    stats = _active_ticket_price_stats(event)
    slug = (getattr(event, 'slug', None) or '').strip() or str(event.pk)
    title = build_seo_title(event)
    description = build_seo_description(event, low_price=stats['low'], currency=currency)
    canonical = event_canonical_url(event)
    json_ld = build_event_json_ld(event, request=request)
    image = event_image_url(event, request=request)

    crumb_items: list[tuple[str, str]] = [('דף הבית', '/')]
    if getattr(event, 'artist_id', None) and getattr(event, 'artist', None):
        artist = event.artist
        artist_slug = (getattr(artist, 'slug', None) or '').strip() or str(artist.pk)
        crumb_items.append((artist_display_name(artist), artist_path(artist_slug)))
    crumb_items.append(((event.name or '').strip() or title, event_path(slug)))

    return {
        'slug': slug,
        'seo_title': title,
        'seo_description': description,
        'canonical_url': canonical,
        'canonical_path': event_path(slug),
        'og_image': image,
        'json_ld': json_ld,
        'breadcrumb_json_ld': build_breadcrumb_json_ld(crumb_items),
        'crawler_html': _event_crawler_html(
            event,
            description=description,
            stats=stats,
            currency=currency,
        ),
        'lowest_price': str(stats['low']) if stats['low'] is not None else None,
        'highest_price': str(stats['high']) if stats['high'] is not None else None,
        'available_ticket_count': stats['count'],
        'currency': currency,
    }


def _event_crawler_html(event, *, description: str, stats: dict[str, Any], currency: str) -> str:
    name = (event.name or '').strip() or 'Event'
    try:
        venue = event.venue_display_name() or event.venue or event.city or ''
    except Exception:
        venue = getattr(event, 'venue', None) or getattr(event, 'city', None) or ''
    date_s = iso_datetime(getattr(event, 'date', None)) or ''
    count = int(stats.get('count') or 0)
    availability = 'זמינים' if count > 0 else 'אזלו'
    price_html = ''
    if stats.get('low') is not None:
        price_html = (
            f'<p>מחיר מ-{_xml_attr(str(stats["low"]))} {_xml_attr(currency)}</p>'
        )
    crumbs = (
        '<nav aria-label="breadcrumb"><ol>'
        '<li>דף הבית</li>'
        f'<li>{_xml_attr(name)}</li>'
        '</ol></nav>'
    )
    return (
        '<article class="seo-crawler-snapshot">'
        f'{crumbs}'
        f'<h1>{_xml_attr(name)}</h1>'
        '<section>'
        '<h2>פרטי האירוע</h2>'
        f'<p>תאריך: {_xml_attr(date_s)}</p>'
        f'<p>מיקום: {_xml_attr(str(venue))}</p>'
        f'<p>כרטיסים: {availability} ({count})</p>'
        f'{price_html}'
        '</section>'
        f'<p>{_xml_attr(description)}</p>'
        '</article>'
    )


def artist_display_name(artist) -> str:
    return (getattr(artist, 'name', None) or '').strip() or 'אמן'


def build_artist_seo_title(artist) -> str:
    name = artist_display_name(artist)
    return _strip_html(f'כרטיסים ל{name} - לוח הופעות וכרטיסים יד שנייה | TradeTix')


def build_artist_seo_description(artist) -> str:
    name = artist_display_name(artist)
    return _strip_html(
        f'מחפשים כרטיסים ל{name}? כל המועדים והכרטיסים הכי שווים מחכים לכם ב-TradeTix. '
        f'קנייה ומכירה בטוחה, עד המחיר המקורי של הכרטיס (בתוספת עמלת שירות בלבד).'
    )


def build_artist_intro(artist) -> str:
    name = artist_display_name(artist)
    return (
        f'כאן תמצאו את כל המועדים, ההופעות והכרטיסים יד שנייה ל{name}. '
        f'קנייה ומכירה מאובטחת.'
    )


def _upcoming_artist_events(artist, *, limit: int = 20):
    from users.models import Event

    return list(
        Event.objects.filter(
            artist=artist,
            status__in=['פעיל', 'סולד אאוט'],
            date__gte=timezone.now() - timedelta(hours=12),
        )
        .order_by('date', 'name')[:limit]
    )


def build_artist_json_ld(artist, *, request=None, upcoming_events=None) -> dict[str, Any]:
    canonical = artist_canonical_url(artist)
    image_url = artist_image_url(artist, request=request)
    data: dict[str, Any] = {
        '@context': 'https://schema.org',
        '@type': 'MusicGroup',
        'name': artist_display_name(artist),
        'url': canonical,
        'image': image_url,
        'description': build_artist_seo_description(artist),
    }
    events = upcoming_events if upcoming_events is not None else _upcoming_artist_events(artist)
    if events:
        data['event'] = [
            {
                '@type': 'Event',
                'name': (event.name or '').strip() or artist_display_name(artist),
                'startDate': iso_datetime(event.date),
                'url': event_canonical_url(event),
            }
            for event in events
        ]
    return data


def build_artist_seo_payload(artist, *, request=None) -> dict[str, Any]:
    slug = (getattr(artist, 'slug', None) or '').strip() or str(artist.pk)
    title = build_artist_seo_title(artist)
    description = build_artist_seo_description(artist)
    intro = build_artist_intro(artist)
    canonical = artist_canonical_url(artist)
    origin = frontend_origin()
    upcoming = _upcoming_artist_events(artist)
    image = artist_image_url(artist, request=request)

    return {
        'slug': slug,
        'seo_title': title,
        'seo_description': description,
        'canonical_url': canonical,
        'canonical_path': artist_path(slug),
        'og_image': image,
        'json_ld': build_artist_json_ld(artist, request=request, upcoming_events=upcoming),
        'breadcrumb_json_ld': build_breadcrumb_json_ld(
            [('דף הבית', '/'), (artist_display_name(artist), artist_path(slug))]
        ),
        'crawler_html': (
            '<article class="seo-crawler-snapshot">'
            f'<h1>כרטיסים ל{_xml_attr(artist_display_name(artist))}</h1>'
            f'<p>{_xml_attr(intro)}</p>'
            f'<p><a href="{_xml_attr(origin)}/how-it-works">'
            'יש לך כרטיס מיותר? לחץ כאן כדי למכור אותו בטוח</a></p>'
            f'{_artist_bottom_seo_crawler_html(artist)}'
            '</article>'
        ),
    }


def _artist_bottom_seo_crawler_html(artist) -> str:
    bottom = (getattr(artist, 'bottom_seo_text', None) or '').strip()
    if not bottom:
        return ''
    return f'<p>{_xml_attr(bottom)}</p>'


def _content_json_path(filename: str) -> Path:
    return Path(__file__).resolve().parents[2] / 'frontend' / 'src' / 'content' / filename


def _load_content_json(filename: str) -> dict[str, Any]:
    path = _content_json_path(filename)
    with path.open(encoding='utf-8') as handle:
        return json.load(handle)


def _crawler_list_html(section: dict[str, Any]) -> str:
    tag = 'ul' if section.get('list') == 'ul' else 'ol'
    items = []
    for item in section.get('items') or []:
        strong = _xml_attr(str(item.get('strong') or ''))
        text = _xml_attr(str(item.get('text') or ''))
        items.append(f'<li><strong>{strong}</strong> {text}</li>')
    return f'<{tag}>{"".join(items)}</{tag}>'


def _quotable_facts_html(heading: str = '') -> str:
    data = _load_content_json('quotable-facts.json')
    title = heading or data.get('heading') or 'עובדות מרכזיות'
    rows = ''.join(
        f'<dt>{_xml_attr(item.get("term") or "")}</dt><dd>{_xml_attr(item.get("detail") or "")}</dd>'
        for item in data.get('items') or []
    )
    return f'<section><h2>{_xml_attr(title)}</h2><dl>{rows}</dl></section>'


def _aggregate_rating_json_ld() -> dict[str, Any] | None:
    """Attach AggregateRating only when trust-stats has 5+ real verified reviews."""
    try:
        from users.trust_stats import public_trust_stats

        reviews = public_trust_stats().get('verified_reviews') or {}
    except Exception:
        return None
    if reviews.get('available') is not True:
        return None
    count = reviews.get('count')
    rating = reviews.get('value')
    if isinstance(count, bool) or not isinstance(count, int) or count < 5:
        return None
    if isinstance(rating, bool) or not isinstance(rating, (int, float)) or rating <= 0 or rating > 5:
        return None
    rounded = round(float(rating), 1)
    rating_text = str(int(rounded)) if float(rounded).is_integer() else str(rounded)
    return {
        '@type': 'AggregateRating',
        'ratingValue': rating_text,
        'reviewCount': str(count),
        'bestRating': '5',
        'worstRating': '1',
    }


def _how_it_works_crawler_html(page: dict[str, Any]) -> str:
    parts = [
        '<article class="seo-crawler-snapshot">',
        f'<h1>{_xml_attr(page.get("h1") or "")}</h1>',
        f'<p>{_xml_attr(page.get("intro") or "")}</p>',
        _quotable_facts_html(),
    ]
    for section in page.get('sections') or []:
        lead = section.get('lead') or ''
        parts.append('<section>')
        parts.append(f'<h2>{_xml_attr(section.get("h2") or "")}</h2>')
        if lead:
            parts.append(f'<p>{_xml_attr(lead)}</p>')
        parts.append(_crawler_list_html(section))
        parts.append('</section>')
    for item in _load_content_json('geo-answers.json').get('items') or []:
        parts.append('<section>')
        parts.append(f'<h2>{_xml_attr(item.get("question") or "")}</h2>')
        parts.append(f'<p>{_xml_attr(item.get("answer") or "")}</p>')
        parts.append('</section>')
    parts.append('</article>')
    return ''.join(parts)


def _faq_items_json_ld(items: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        '@context': 'https://schema.org',
        '@type': 'FAQPage',
        'mainEntity': [
            {
                '@type': 'Question',
                'name': item.get('question') or '',
                'acceptedAnswer': {'@type': 'Answer', 'text': item.get('answer') or ''},
            }
            for item in items
        ],
    }


def _organization_json_ld(origin: str) -> dict[str, Any]:
    data: dict[str, Any] = {
        '@context': 'https://schema.org',
        '@type': 'Organization',
        'name': 'TradeTix',
        'url': f'{origin}/',
        'logo': f'{origin}/icon-512.png',
        'email': 'tradetix.support@gmail.com',
        'taxID': '213116213',
        'areaServed': 'IL',
        'contactPoint': [
            {
                '@type': 'ContactPoint',
                'contactType': 'customer support',
                'email': 'tradetix.support@gmail.com',
                'availableLanguage': ['Hebrew', 'he'],
                'areaServed': 'IL',
            },
            {
                '@type': 'ContactPoint',
                'contactType': 'customer support',
                'telephone': '+972-55-721-4170',
                'url': 'https://wa.me/972557214170',
                'availableLanguage': ['Hebrew', 'he'],
                'areaServed': 'IL',
            },
        ],
        'sameAs': ['https://www.trustpilot.com/review/tradetix.co.il'],
    }
    rating = _aggregate_rating_json_ld()
    if rating:
        data['aggregateRating'] = rating
    return data


def _guide_crawler_html(page: dict[str, Any]) -> str:
    parts = [
        '<article class="seo-crawler-snapshot">',
        f'<h1>{_xml_attr(page.get("h1") or "")}</h1>',
        f'<p>{_xml_attr(page.get("intro") or "")}</p>',
    ]
    for section in page.get('sections') or []:
        parts.append('<section>')
        parts.append(f'<h2>{_xml_attr(section.get("h2") or "")}</h2>')
        for paragraph in section.get('paragraphs') or []:
            parts.append(f'<p>{_xml_attr(paragraph)}</p>')
        items = section.get('items') or []
        if items:
            parts.append('<ul>')
            parts.extend(f'<li>{_xml_attr(item)}</li>' for item in items)
            parts.append('</ul>')
        parts.append('</section>')
    comparison = page.get('comparison') or {}
    rows = comparison.get('rows') or []
    if rows:
        parts.append(f'<table><caption>{_xml_attr(comparison.get("caption") or "")}</caption>')
        parts.append('<thead><tr><th>נושא</th><th>קבוצות פייסבוק</th><th>TradeTix</th></tr></thead><tbody>')
        for row in rows:
            parts.append(
                '<tr>'
                f'<th>{_xml_attr(row.get("topic") or "")}</th>'
                f'<td>{_xml_attr(row.get("facebook") or "")}</td>'
                f'<td>{_xml_attr(row.get("tradetix") or "")}</td>'
                '</tr>'
            )
        parts.append('</tbody></table>')
    for item in page.get('faqs') or []:
        parts.append(
            '<section>'
            f'<h2>{_xml_attr(item.get("question") or "")}</h2>'
            f'<p>{_xml_attr(item.get("answer") or "")}</p>'
            '</section>'
        )
    parts.append('</article>')
    return ''.join(parts)


def robots_txt_body(origin: str) -> str:
    agents = (
        'OAI-SearchBot',
        'ChatGPT-User',
        'GPTBot',
        'PerplexityBot',
        'ClaudeBot',
        'Claude-Web',
        'Google-Extended',
        'Googlebot',
        'Bingbot',
        '*',
    )
    disallowed = (
        '/admin-panel',
        '/admin',
        '/api/',
        '/checkout',
        '/account',
        '/profile',
        '/my-tickets',
        '/dashboard',
    )
    groups = []
    for agent in agents:
        lines = [f'User-agent: {agent}', 'Allow: /']
        lines.extend(f'Disallow: {path}' for path in disallowed)
        groups.append('\n'.join(lines))
    del origin  # Sitemap host is the public www property, not the request origin.
    return '\n\n'.join(groups) + '\n\nSitemap: https://www.tradetix.co.il/sitemap.xml\n'


def _how_to_sell_faq_json_ld(page: dict[str, Any]) -> dict[str, Any]:
    return {
        '@context': 'https://schema.org',
        '@type': 'FAQPage',
        'mainEntity': [
            {
                '@type': 'Question',
                'name': item.get('question') or '',
                'acceptedAnswer': {'@type': 'Answer', 'text': item.get('answer') or ''},
            }
            for item in page.get('faqs') or []
        ],
    }


def _how_to_sell_crawler_html(page: dict[str, Any]) -> str:
    steps = ''.join(
        f'<li><strong>{_xml_attr(item.get("name") or "")}</strong> {_xml_attr(item.get("text") or "")}</li>'
        for item in page.get('steps') or []
    )
    faqs = ''.join(
        '<section>'
        f'<h2>{_xml_attr(item.get("question") or "")}</h2>'
        f'<p>{_xml_attr(item.get("answer") or "")}</p>'
        '</section>'
        for item in page.get('faqs') or []
    )
    return (
        '<article class="seo-crawler-snapshot">'
        f'<h1>{_xml_attr(page.get("h1") or "")}</h1>'
        f'<p>{_xml_attr(page.get("intro") or "")}</p>'
        '<section>'
        f'<h2>{_xml_attr(page.get("steps_h2") or "")}</h2>'
        f'<p>{_xml_attr(page.get("steps_lead") or "")}</p>'
        f'<ol>{steps}</ol>'
        '</section>'
        f'{faqs}'
        '</article>'
    )


def _sell_new_crawler_html(page: dict[str, Any]) -> str:
    steps = ''.join(
        f'<li><strong>{_xml_attr(item.get("name") or "")}</strong> {_xml_attr(item.get("text") or "")}</li>'
        for item in page.get('steps') or []
    )
    faqs = ''.join(
        '<section>'
        f'<h2>{_xml_attr(item.get("question") or "")}</h2>'
        f'<p>{_xml_attr(item.get("answer") or "")}</p>'
        '</section>'
        for item in page.get('faqs') or []
    )
    return (
        '<article class="seo-crawler-snapshot">'
        '<h1>מכירת כרטיס ב-TradeTix</h1>'
        '<p>0% עמלה למוכרים, אימות טלפון חובה, והכסף מוחזק אצלנו עד 36 שעות לאחר ההופעה.</p>'
        '<section><h2>איך למכור כרטיס ב-3 צעדים</h2>'
        f'<ol>{steps}</ol></section>'
        f'{faqs}'
        '</article>'
    )


def _faq_crawler_html(page: dict[str, Any]) -> str:
    parts = [
        '<article class="seo-crawler-snapshot">',
        f'<h1>{_xml_attr(page.get("h1") or "")}</h1>',
        f'<p>{_xml_attr(page.get("intro") or "")}</p>',
    ]
    for item in page.get('items') or []:
        parts.append(
            '<section>'
            f'<h2>{_xml_attr(item.get("question") or "")}</h2>'
            f'<p>{_xml_attr(item.get("answer") or "")}</p>'
            '</section>'
        )
    parts.append('</article>')
    return ''.join(parts)


def _how_it_works_json_ld(page: dict[str, Any]) -> dict[str, Any]:
    sell = next((s for s in page.get('sections') or [] if s.get('id') == 'sell'), None)
    buy = next((s for s in page.get('sections') or [] if s.get('id') == 'buy'), None)

    def steps(section: dict[str, Any] | None) -> list[dict[str, Any]]:
        out = []
        for index, item in enumerate((section or {}).get('items') or [], start=1):
            strong = str(item.get('strong') or '').rstrip(':')
            out.append(
                {
                    '@type': 'HowToStep',
                    'position': index,
                    'name': strong,
                    'text': f'{item.get("strong") or ""} {item.get("text") or ""}'.strip(),
                }
            )
        return out

    return {
        '@context': 'https://schema.org',
        '@graph': [
            {
                '@type': 'HowTo',
                'name': 'איך למכור כרטיס להופעה ב-TradeTix',
                'description': (sell or {}).get('lead') or page.get('description') or '',
                'step': steps(sell),
            },
            {
                '@type': 'HowTo',
                'name': 'איך לקנות כרטיסים יד שניה ב-TradeTix',
                'description': (buy or {}).get('lead') or page.get('description') or '',
                'step': steps(buy),
            },
        ],
    }


_STATIC_CRUMB_NAMES = {
    '/how-it-works': 'איך זה עובד',
    '/how-to-sell': 'איך למכור כרטיס',
    '/faq': 'שאלות ותשובות',
    '/about': 'אודות',
    '/contact': 'צור קשר',
    '/terms': 'תקנון',
    '/privacy': 'פרטיות',
    '/refunds': 'החזרים',
    '/cancel-transaction': 'ביטול עסקה',
    '/buyer-guarantee': 'הגנת הקונה',
    '/accessibility': 'נגישות',
    '/sell/new': 'מכירת כרטיס',
    '/safe-ticket-buying-guide': 'מדריך לקנייה בטוחה',
    '/facebook-vs-tradetix': 'קבוצות פייסבוק מול TradeTix',
}


def _page_breadcrumbs(route: str, name: str | None = None) -> dict[str, Any]:
    if route == '/':
        return build_breadcrumb_json_ld([('דף הבית', '/')])
    label = name or _STATIC_CRUMB_NAMES.get(route) or route
    return build_breadcrumb_json_ld([('דף הבית', '/'), (label, route)])


def get_static_page_seo(path: str) -> dict[str, Any] | None:
    """Title/description/JSON-LD/crawler HTML for marketing routes (no JS required)."""
    route = path if str(path).startswith('/') else f'/{path}'
    if route != '/' :
        route = route.rstrip('/') or '/'
    origin = frontend_origin()
    og_image = f'{origin}/og-share.png?v=2'
    from users.geo_pages import geo_static_page

    geo = geo_static_page(route, origin)
    if geo:
        return geo
    if route == '/how-it-works':
        page = _load_content_json('how-it-works.json')
        return {
            'seo_title': page.get('h1') or DEFAULT_SITE_TITLE,
            'seo_description': page.get('description') or DEFAULT_SITE_DESCRIPTION,
            'canonical_url': f'{origin}/how-it-works',
            'og_image': og_image,
            'json_ld': _how_it_works_json_ld(page),
            'extra_json_ld': [_faq_items_json_ld(_load_content_json('geo-answers.json').get('items') or [])],
            'breadcrumb_json_ld': _page_breadcrumbs(route),
            'crawler_html': _how_it_works_crawler_html(page),
        }
    if route == '/how-to-sell':
        page = _load_content_json('how-to-sell.json')
        return {
            'seo_title': page.get('title') or page.get('h1') or DEFAULT_SITE_TITLE,
            'seo_description': page.get('description') or DEFAULT_SITE_DESCRIPTION,
            'canonical_url': f'{origin}/how-to-sell',
            'og_image': og_image,
            'json_ld': _how_to_sell_faq_json_ld(page),
            'breadcrumb_json_ld': _page_breadcrumbs(route),
            'crawler_html': _how_to_sell_crawler_html(page),
        }
    if route == '/faq':
        page = _load_content_json('faq-crawler.json')
        return {
            'seo_title': page.get('title') or DEFAULT_SITE_TITLE,
            'seo_description': page.get('description') or DEFAULT_SITE_DESCRIPTION,
            'canonical_url': f'{origin}/faq',
            'og_image': og_image,
            'json_ld': {
                '@context': 'https://schema.org',
                '@type': 'FAQPage',
                'mainEntity': [
                    {
                        '@type': 'Question',
                        'name': item.get('question') or '',
                        'acceptedAnswer': {'@type': 'Answer', 'text': item.get('answer') or ''},
                    }
                    for item in page.get('items') or []
                ],
            },
            'breadcrumb_json_ld': _page_breadcrumbs(route),
            'crawler_html': _faq_crawler_html(page),
        }
    if route == '/':
        return {
            'seo_title': DEFAULT_SITE_TITLE,
            'seo_description': DEFAULT_SITE_DESCRIPTION,
            'canonical_url': f'{origin}/',
            'og_image': og_image,
            'json_ld': {
                '@context': 'https://schema.org',
                '@type': 'WebSite',
                'name': 'TradeTix',
                'url': f'{origin}/',
                'description': DEFAULT_SITE_DESCRIPTION,
                'inLanguage': 'he-IL',
                'potentialAction': {
                    '@type': 'SearchAction',
                    'target': {
                        '@type': 'EntryPoint',
                        'urlTemplate': f'{origin}/?q={{search_term_string}}',
                    },
                    'query-input': 'required name=search_term_string',
                },
            },
            'extra_json_ld': [_organization_json_ld(origin)],
            'breadcrumb_json_ld': _page_breadcrumbs(route),
            'crawler_html': (
                '<article class="seo-crawler-snapshot">'
                f'<h1>{_xml_attr(DEFAULT_SITE_TITLE)}</h1>'
                f'<p>{_xml_attr(DEFAULT_SITE_DESCRIPTION)}</p>'
                '<p>TradeTix היא זירת מסחר בטוחה לכרטיסים יד שנייה בישראל. '
                'קנייה ומכירה עם תשלום מאובטח והגנה על הכסף.</p>'
                '<ol><li>בחירת כרטיס ומושב ותשלום מאובטח</li><li>קבלת הכרטיס דיגיטלית מיד</li><li>הכסף עובר למוכר 36 שעות אחרי תום האירוע</li></ol>'
                '</article>'
            ),
        }
    if route in ('/safe-ticket-buying-guide', '/facebook-vs-tradetix'):
        filename = (
            'safe-ticket-buying-guide.json'
            if route == '/safe-ticket-buying-guide'
            else 'facebook-vs-tradetix.json'
        )
        guide = _load_content_json(filename)
        return {
            'seo_title': guide.get('title') or DEFAULT_SITE_TITLE,
            'seo_description': guide.get('description') or DEFAULT_SITE_DESCRIPTION,
            'canonical_url': f'{origin}{route}',
            'og_image': og_image,
            'json_ld': _faq_items_json_ld(guide.get('faqs') or []),
            'breadcrumb_json_ld': _page_breadcrumbs(route, guide.get('h1') or route),
            'crawler_html': _guide_crawler_html(guide),
        }
    if route == '/sell/new':
        page = _load_content_json('how-to-sell.json')
        meta = _static_page_meta().get(route) or {}
        return {
            'seo_title': meta.get('title') or 'מכירת כרטיס להופעה ב-0% עמלה | TradeTix',
            'seo_description': meta.get('description') or page.get('description') or DEFAULT_SITE_DESCRIPTION,
            'canonical_url': f'{origin}/sell/new',
            'og_image': og_image,
            'json_ld': _how_to_sell_faq_json_ld(page),
            'breadcrumb_json_ld': _page_breadcrumbs(route),
            'crawler_html': _sell_new_crawler_html(page),
        }
    if route == '/buyer-guarantee':
        meta = _static_page_meta().get(route) or {}
        title = meta.get('title') or 'הגנת הקונה | TradeTix'
        description = meta.get('description') or DEFAULT_SITE_DESCRIPTION
        return {
            'seo_title': title,
            'seo_description': description,
            'canonical_url': f'{origin}/buyer-guarantee',
            'og_image': og_image,
            'json_ld': {
                '@context': 'https://schema.org',
                '@type': 'WebPage',
                'name': title,
                'url': f'{origin}/buyer-guarantee',
                'description': description,
                'inLanguage': 'he-IL',
            },
            'breadcrumb_json_ld': _page_breadcrumbs(route),
            'crawler_html': (
                '<article class="seo-crawler-snapshot">'
                '<h1>הגנת הקונה</h1>'
                f'<p>{_xml_attr(description)}</p>'
                f'{_quotable_facts_html("תנאי ההגנה בקצרה")}'
                '<section><h2>איך פותחים מחלוקת בשער האירוע?</h2>'
                '<ol><li>דווחו בהקדם, ולא יאוחר משעה אחת אחרי סיום האירוע.</li>'
                '<li>צרפו ראיה סבירה מהמקום: סרטון, צילום שגיאה, או אישור בכתב או בהקלטה.</li>'
                '<li>וואטסאפ 055-7214170 או tradetix.support@gmail.com.</li></ol></section>'
                '</article>'
            ),
        }
    meta = _static_page_meta().get(route)
    if meta:
        title = meta.get('title') or DEFAULT_SITE_TITLE
        description = meta.get('description') or DEFAULT_SITE_DESCRIPTION
        crumb_name = _STATIC_CRUMB_NAMES.get(route) or title
        return {
            'seo_title': title,
            'seo_description': description,
            'canonical_url': f'{origin}{route}',
            'og_image': og_image,
            'json_ld': {
                '@context': 'https://schema.org',
                '@type': 'WebPage',
                'name': title,
                'url': f'{origin}{route}',
                'description': description,
                'inLanguage': 'he-IL',
            },
            'breadcrumb_json_ld': _page_breadcrumbs(route, crumb_name),
            'crawler_html': (
                '<article class="seo-crawler-snapshot">'
                f'<h1>{_xml_attr(title)}</h1>'
                f'<p>{_xml_attr(description)}</p>'
                '</article>'
            ),
        }
    return None


def _static_page_meta() -> dict[str, Any]:
    try:
        return _load_content_json('static-page-meta.json')
    except OSError:
        return {}


_TITLE_TAG_RE = re.compile(r'<title[^>]*>[\s\S]*?</title>', re.I)


def inject_seo_into_html(html: str, seo: dict[str, Any]) -> str:
    """
    Replace/augment <title>, description, canonical, Open Graph, and inject JSON-LD
    into an SPA index.html for crawler-visible first paint.
    """
    title = _strip_html(str(seo.get('seo_title') or 'TradeTix'))
    description = _strip_html(str(seo.get('seo_description') or ''))
    canonical = str(seo.get('canonical_url') or '')
    og_image = str(seo.get('og_image') or '')
    json_ld = seo.get('json_ld') or {}
    crawler_html = str(seo.get('crawler_html') or '').strip()
    scripts = [_json_ld_script_tag(json_ld, 'tradetix-jsonld')] if json_ld else []
    breadcrumb_ld = seo.get('breadcrumb_json_ld')
    if breadcrumb_ld:
        scripts.append(_json_ld_script_tag(breadcrumb_ld, 'tradetix-breadcrumb-jsonld'))
    extra = seo.get('extra_json_ld') or []
    if isinstance(extra, dict):
        extra = [extra]
    for index, node in enumerate(extra):
        if node:
            scripts.append(_json_ld_script_tag(node, f'tradetix-extra-jsonld-{index}'))

    # index.html ships <title data-rh="true">…</title>; match any attributes and drop
    # every existing <title> so crawlers see exactly one, ours.
    title_tag = f'<title>{_xml_attr(title)}</title>'
    if _TITLE_TAG_RE.search(html):
        seen = []

        def _swap(_match):
            seen.append(1)
            return title_tag if len(seen) == 1 else ''

        html = _TITLE_TAG_RE.sub(_swap, html)
    else:
        html = html.replace('</head>', f'{title_tag}</head>', 1)

    meta_block = f'''
    <!-- TradeTix SEO (server-injected for crawlers) -->
    <meta name="robots" content="index, follow" />
    <meta name="description" content="{_xml_attr(description)}" />
    <link rel="canonical" href="{_xml_attr(canonical)}" />
    <meta property="og:type" content="website" />
    <meta property="og:site_name" content="TradeTix" />
    <meta property="og:locale" content="he_IL" />
    <meta property="og:title" content="{_xml_attr(title)}" />
    <meta property="og:description" content="{_xml_attr(description)}" />
    <meta property="og:url" content="{_xml_attr(canonical)}" />
    <meta property="og:image" content="{_xml_attr(og_image)}" />
    <meta name="twitter:card" content="summary_large_image" />
    <meta name="twitter:title" content="{_xml_attr(title)}" />
    <meta name="twitter:description" content="{_xml_attr(description)}" />
    <meta name="twitter:image" content="{_xml_attr(og_image)}" />
    {''.join(scripts)}
    '''

    html = re.sub(
        r'<meta\s+name=["\']description["\'][^>]*>',
        '',
        html,
        flags=re.I,
    )
    html = re.sub(r'<meta\s+name=["\']robots["\'][^>]*>', '', html, flags=re.I)
    html = re.sub(r'<link\s+rel=["\']canonical["\'][^>]*>', '', html, flags=re.I)
    html = re.sub(r'<meta\s+property=["\']og:[^"\']+["\'][^>]*>', '', html, flags=re.I)
    html = re.sub(r'<meta\s+name=["\']twitter:[^"\']+["\'][^>]*>', '', html, flags=re.I)
    html = html.replace('</head>', meta_block + '\n</head>', 1)

    if crawler_html:
        html = html.replace('<div id="root"></div>', f'<div id="root">{crawler_html}</div>', 1)
    else:
        noscript = (
            f'<noscript><article><h1>{_xml_attr(title)}</h1>'
            f'<p>{_xml_attr(description)}</p>'
            f'<p><a href="{_xml_attr(canonical)}">Tickets</a></p></article></noscript>'
        )
        if '<div id="root">' in html:
            html = html.replace('<div id="root"></div>', f'<div id="root"></div>{noscript}', 1)
    return html


def _json_ld_script_tag(data: Any, script_id: str) -> str:
    ld_text = json.dumps(data or {}, ensure_ascii=False).replace('<', '\\u003c')
    return f'<script type="application/ld+json" id="{script_id}">{ld_text}</script>'


def _xml_attr(value: str) -> str:
    return (
        (value or '')
        .replace('&', '&amp;')
        .replace('"', '&quot;')
        .replace('<', '&lt;')
        .replace('>', '&gt;')
    )


SITEMAP_STATIC_PATHS = (
    '/',
    '/how-it-works',
    '/how-to-sell',
    '/faq',
    '/about',
    '/contact',
    '/terms',
    '/privacy',
    '/refunds',
    '/cancel-transaction',
    '/buyer-guarantee',
    '/accessibility',
    '/safe-ticket-buying-guide',
    '/facebook-vs-tradetix',
    '/sell/new',
    '/today',
    '/last-minute',
    '/venues',
    '/venues/pais-arena-jerusalem',
    '/venues/menora-mivtachim',
    '/venues/park-hayarkon',
    '/venues/caesarea-amphitheater',
    '/venues/bloomfield-stadium',
    '/venues/live-park-rishon',
)


def build_sitemap_xml() -> str:
    """XML sitemap of static marketing pages, artist hubs, and upcoming events."""
    from users.models import Artist, Event

    origin = frontend_origin()
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
    ]
    # Static pages: no <lastmod>. Stamping "today" on every request is a false freshness
    # signal and teaches Google to ignore our lastmod values altogether.
    for path in SITEMAP_STATIC_PATHS:
        loc = f'{origin}/' if path == '/' else f'{origin}{path}'
        freq = 'daily' if path == '/' else 'weekly'
        lines.append(
            f'  <url><loc>{_xml_attr(loc)}</loc><changefreq>{freq}</changefreq></url>'
        )
    cutoff = timezone.now() - timedelta(hours=12)
    upcoming_events = Event.objects.filter(status__in=['פעיל', 'סולד אאוט']).filter(date__gte=cutoff)
    artist_ids = upcoming_events.filter(artist_id__isnull=False).values_list('artist_id', flat=True).distinct()
    artists = (
        Artist.objects.filter(pk__in=artist_ids)
        .exclude(slug__isnull=True)
        .exclude(slug='')
        .only('id', 'slug', 'updated_at')
        .order_by('name')[:2000]
    )
    for artist in artists:
        loc = artist_canonical_url(artist)
        lastmod = ''
        updated = getattr(artist, 'updated_at', None)
        if updated:
            lastmod = f'<lastmod>{timezone.localtime(updated).date().isoformat()}</lastmod>'
        lines.append(
            f'  <url><loc>{_xml_attr(loc)}</loc>{lastmod}<changefreq>weekly</changefreq></url>'
        )
    # Events with live listings first (most valuable URLs), then soonest date.
    # lastmod = latest of the event row and any of its tickets (listing added/sold/changed).
    active_listing = Q(tickets__status='active', tickets__available_quantity__gt=0)
    qs = (
        upcoming_events.annotate(
            _listing_count=Count('tickets', filter=active_listing),
            _ticket_updated=Max('tickets__updated_at'),
        )
        .only('id', 'slug', 'updated_at', 'date')
        .order_by(
            Case(When(_listing_count__gt=0, then=Value(0)), default=Value(1), output_field=IntegerField()),
            'date',
            'id',
        )[:5000]
    )
    for event in qs:
        loc = event_canonical_url(event)
        lastmod = ''
        stamps = [d for d in (getattr(event, 'updated_at', None), getattr(event, '_ticket_updated', None)) if d]
        if stamps:
            lastmod = f'<lastmod>{timezone.localtime(max(stamps)).date().isoformat()}</lastmod>'
        lines.append(
            f'  <url><loc>{_xml_attr(loc)}</loc>{lastmod}<changefreq>daily</changefreq></url>'
        )
    lines.append('</urlset>')
    return '\n'.join(lines)


def cached_sitemap_xml(*, ttl: float = 60.0) -> str:
    now = time.time()
    cached = _SITEMAP_CACHE.get('xml') or ''
    if cached and now - float(_SITEMAP_CACHE.get('at') or 0) < ttl:
        return str(cached)
    xml = build_sitemap_xml()
    _SITEMAP_CACHE['at'] = now
    _SITEMAP_CACHE['xml'] = xml
    return xml


def load_spa_index_html() -> str:
    from django.http import Http404

    index = Path(settings.STATIC_ROOT) / 'index.html'
    if not index.is_file():
        raise Http404('index.html missing — run build_render.sh then collectstatic.')
    mtime = index.stat().st_mtime
    if _SPA_INDEX_CACHE.get('html') and _SPA_INDEX_CACHE.get('mtime') == mtime:
        return str(_SPA_INDEX_CACHE['html'])
    html = index.read_text(encoding='utf-8')
    _SPA_INDEX_CACHE['mtime'] = mtime
    _SPA_INDEX_CACHE['html'] = html
    return html


def resolve_event_by_identifier(identifier: str, queryset=None):
    from django.shortcuts import get_object_or_404

    from users.models import Event

    qs = queryset if queryset is not None else Event.objects.all()
    key = normalize_event_identifier(identifier)
    if not key:
        raise Event.DoesNotExist
    if key.isdigit():
        return get_object_or_404(qs, pk=int(key))
    by_slug = qs.filter(slug=key).first()
    if by_slug is not None:
        return by_slug
    by_legacy = qs.filter(legacy_slug=key).first()
    if by_legacy is not None:
        return by_legacy
    return get_object_or_404(qs, slug=key)


def resolve_artist_by_identifier(identifier: str, queryset=None):
    from django.shortcuts import get_object_or_404

    from users.models import Artist

    qs = queryset if queryset is not None else Artist.objects.all()
    key = (identifier or '').strip()
    if not key:
        raise Artist.DoesNotExist
    if key.isdigit():
        return get_object_or_404(qs, pk=int(key))
    found = qs.filter(slug=key).first()
    if found is not None:
        return found
    # Old Hebrew slugs (/artist/ישי-ריבו) keep working after the move to ASCII slugs.
    if not key.isascii():
        name_guess = re.sub(r'[-_]+', ' ', key).strip()
        match = qs.filter(name__iexact=name_guess).order_by('pk').first()
        if match is not None:
            return match
        for artist in qs.filter(name__icontains=name_guess.split(' ')[0]).order_by('pk')[:50]:
            if slugify(artist.name or '', allow_unicode=True) == key:
                return artist
    return get_object_or_404(qs, slug=key)
