"""IndexNow pings for Bing / ChatGPT Search. Failures must never break a save."""

import json
import logging
import sys
from urllib.error import URLError
from urllib.request import Request, urlopen

from django.conf import settings

from users.seo import event_path, event_public_slug
from users.venues_geo import venue_paths, venue_slug_for_event

logger = logging.getLogger(__name__)

INDEXNOW_ENDPOINT = 'https://api.indexnow.org/indexnow'
CORE_PATHS = ('/today', '/last-minute', '/venues', '/')


def indexnow_key() -> str:
    return (getattr(settings, 'INDEXNOW_KEY', '') or '').strip()


def indexnow_origin() -> str:
    return (getattr(settings, 'INDEXNOW_HOST', '') or 'https://www.tradetix.co.il').rstrip('/')


def indexnow_enabled() -> bool:
    """Off unless INDEXNOW_ENABLED. Also off during the Django test runner."""
    if 'test' in sys.argv:
        return False
    return bool(getattr(settings, 'INDEXNOW_ENABLED', False))


def absolute_indexnow_url(path: str) -> str:
    origin = indexnow_origin()
    if path in ('', '/'):
        return f'{origin}/'
    return f'{origin}{path if path.startswith("/") else "/" + path}'


def event_indexnow_urls(event) -> list[str]:
    slug = event_public_slug(event)
    urls = []
    if slug:
        urls.append(absolute_indexnow_url(event_path(slug)))
    urls.append(absolute_indexnow_url('/today'))
    urls.append(absolute_indexnow_url('/last-minute'))
    venue_slug = venue_slug_for_event(event)
    if venue_slug:
        urls.append(absolute_indexnow_url(f'/venues/{venue_slug}'))
    return list(dict.fromkeys(urls))


def catalog_indexnow_urls(events) -> list[str]:
    urls = [absolute_indexnow_url(path) for path in (*CORE_PATHS, *venue_paths())]
    for event in events:
        slug = event_public_slug(event)
        if slug:
            urls.append(absolute_indexnow_url(event_path(slug)))
    return list(dict.fromkeys(urls))


def notify_indexnow(urls: list[str]) -> None:
    """POST urlList to IndexNow. Swallows every error."""
    try:
        if not indexnow_enabled():
            return
        key = indexnow_key()
        clean = [url for url in (urls or []) if url]
        if not key or not clean:
            return
        origin = indexnow_origin()
        host = origin.split('://', 1)[-1].split('/')[0]
        payload = {
            'host': host,
            'key': key,
            'keyLocation': f'{origin}/{key}.txt',
            'urlList': clean[:10000],
        }
        request = Request(
            INDEXNOW_ENDPOINT,
            data=json.dumps(payload).encode('utf-8'),
            headers={'Content-Type': 'application/json; charset=utf-8'},
            method='POST',
        )
        with urlopen(request, timeout=5) as response:
            response.read(256)
    except (URLError, TimeoutError, OSError, ValueError):
        logger.warning('IndexNow notify failed', exc_info=True)
    except Exception:
        logger.exception('IndexNow notify failed unexpectedly')
