"""
Global API error surface: return JSON instead of Django HTML for unhandled exceptions.

When DEBUG=False, never expose exception messages or tracebacks to clients.
"""
from __future__ import annotations

import logging
import traceback

from django.conf import settings
from django.contrib.auth.signals import user_logged_in, user_login_failed
from django.dispatch import receiver
from django.http import HttpResponse, JsonResponse

logger = logging.getLogger(__name__)

# 'unsafe-inline' is required: frontend/index.html bootstraps GA/GTM/Meta inline,
# and Django admin uses inline scripts. script-src stays host-locked.
HTML_CONTENT_SECURITY_POLICY = (
    "default-src 'self'; "
    "base-uri 'self'; "
    "object-src 'none'; "
    "frame-ancestors 'self'; "
    "script-src 'self' 'unsafe-inline' "
    "https://www.googletagmanager.com https://www.google-analytics.com "
    "https://www.googleadservices.com https://googleads.g.doubleclick.net "
    "https://connect.facebook.net; "
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
    "font-src 'self' https://fonts.gstatic.com data:; "
    "img-src 'self' data: blob: https:; "
    "connect-src 'self' https: http://localhost:* http://127.0.0.1:*; "
    "frame-src 'self' https://*.payme.io https://*.paymeservice.com "
    "https://www.googletagmanager.com https://www.facebook.com; "
    "form-action 'self' https://*.payme.io https://*.paymeservice.com"
)

API_CONTENT_SECURITY_POLICY = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'"


class SecurityHeadersMiddleware:
    """CSP, nosniff, frame denial, and HSTS on responses that do not already set them."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        response.setdefault('X-Content-Type-Options', 'nosniff')
        response.setdefault('X-Frame-Options', 'DENY')
        response.setdefault('Referrer-Policy', 'strict-origin-when-cross-origin')
        response.setdefault('Permissions-Policy', 'camera=(), microphone=(), geolocation=()')
        if not getattr(settings, 'DEBUG', True):
            response.setdefault(
                'Strict-Transport-Security',
                'max-age=15552000; includeSubDomains',
            )
        if 'Content-Security-Policy' not in response:
            content_type = response.get('Content-Type') or ''
            if content_type.startswith('text/html'):
                response['Content-Security-Policy'] = HTML_CONTENT_SECURITY_POLICY
            else:
                response['Content-Security-Policy'] = API_CONTENT_SECURITY_POLICY
        return response


class GlobalExceptionJSONMiddleware:
    """Catch unhandled exceptions and return a safe JsonResponse(500)."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_exception(self, request, exception):
        tb = traceback.format_exc()
        msg = str(exception) if exception else repr(exception)
        logger.exception('Unhandled exception (GlobalExceptionJSONMiddleware): %s', msg)
        if settings.DEBUG:
            payload = {
                'error': msg,
                'traceback': tb,
                'path': request.path,
            }
        else:
            payload = {
                'error': 'Internal server error',
                'detail': 'אירעה שגיאה בשרת. אנא נסו שוב מאוחר יותר.',
            }
        return JsonResponse(payload, status=500)


ADMIN_LOGIN_MAX_FAILURES = 10
ADMIN_LOGIN_WINDOW_SECONDS = 15 * 60


def _admin_login_keys(request, username: str):
    import hashlib

    from users.consent import client_ip_from_meta

    keys = [f'admin_login_fail:ip:{client_ip_from_meta(request.META) or "unknown"}']
    username = (username or '').strip().lower()[:254]
    if username:
        digest = hashlib.sha256(username.encode()).hexdigest()[:32]
        keys.append(f'admin_login_fail:user:{digest}')
    return keys


def _incr_with_ttl(key: str, ttl: int) -> None:
    from django.core.cache import cache

    if cache.add(key, 1, ttl):
        return
    try:
        cache.incr(key)
    except ValueError:
        cache.set(key, 1, ttl)


def _is_admin_login_request(request) -> bool:
    return request.path == f'/{settings.ADMIN_URL_PATH}login/'


@receiver(user_login_failed)
def _count_admin_login_failure(sender, credentials=None, request=None, **kwargs):
    if request is None or not _is_admin_login_request(request):
        return
    for key in _admin_login_keys(request, (credentials or {}).get('username', '')):
        _incr_with_ttl(key, ADMIN_LOGIN_WINDOW_SECONDS)


@receiver(user_logged_in)
def _reset_admin_login_failures(sender, request=None, user=None, **kwargs):
    if request is None or not _is_admin_login_request(request):
        return
    from django.core.cache import cache

    # Only the per-username counter is reset; the per-IP one keeps limiting spraying.
    keys = _admin_login_keys(request, getattr(user, 'get_username', lambda: '')())
    cache.delete_many(keys[1:])


class AdminLoginBruteForceMiddleware:
    """Block POSTs to the admin login after repeated failures (per IP and per username)."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.method == 'POST' and _is_admin_login_request(request):
            from django.core.cache import cache

            username = request.POST.get('username', '')
            if any(
                (cache.get(key) or 0) >= ADMIN_LOGIN_MAX_FAILURES
                for key in _admin_login_keys(request, username)
            ):
                return HttpResponse(
                    'יותר מדי ניסיונות התחברות שגויים. נסו שוב בעוד 15 דקות.',
                    status=429,
                    content_type='text/plain; charset=utf-8',
                )
        return self.get_response(request)
