"""
Global API error surface: return JSON instead of Django HTML for unhandled exceptions.

When DEBUG=False, never expose exception messages or tracebacks to clients.
"""
from __future__ import annotations

import logging
import traceback

from django.conf import settings
from django.http import JsonResponse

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
