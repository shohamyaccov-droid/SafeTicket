"""Sentry error alerts. No PII leaves the server: no bodies, cookies, query strings or auth headers."""
from __future__ import annotations

import os

_DROP_HEADERS = {'authorization', 'cookie', 'x-csrftoken', 'x-payme-signature'}


def scrub_event(event, hint=None):
    request = event.get('request') or {}
    request.pop('data', None)
    request.pop('cookies', None)
    request.pop('query_string', None)  # may carry guest-order or ticket-download tokens
    headers = request.get('headers') or {}
    for key in list(headers):
        if key.lower() in _DROP_HEADERS:
            headers[key] = '[removed]'
    user = event.get('user')
    if user:
        event['user'] = {'id': user['id']} if user.get('id') else {}
    return event


def init_sentry(dsn: str, *, debug: bool) -> None:
    import sentry_sdk

    sentry_sdk.init(
        dsn=dsn,
        environment=os.environ.get('SENTRY_ENVIRONMENT', 'development' if debug else 'production'),
        release=os.environ.get('RENDER_GIT_COMMIT') or None,
        send_default_pii=False,
        traces_sample_rate=float(os.environ.get('SENTRY_TRACES_SAMPLE_RATE', '0.05')),
        before_send=scrub_event,
    )
