"""Public support contact details used in customer emails.

Single backend source for the support WhatsApp/email shown to buyers and sellers.
Defaults mirror frontend/src/config/legalConfig.js (SUPPORT_EMAIL, SUPPORT_WHATSAPP_*);
keep them in sync. Each value can be overridden by a Django setting of the same name.
"""
from __future__ import annotations

from django.conf import settings

_DEFAULT_SUPPORT_EMAIL = 'tradetix.support@gmail.com'
_DEFAULT_SUPPORT_WHATSAPP_DISPLAY = '055-7214170'
_DEFAULT_SUPPORT_WHATSAPP_URL = 'https://wa.me/972557214170'


def support_contact_email() -> str:
    return (getattr(settings, 'SUPPORT_EMAIL', '') or '').strip() or _DEFAULT_SUPPORT_EMAIL


def support_whatsapp_display() -> str:
    return (getattr(settings, 'SUPPORT_WHATSAPP_DISPLAY', '') or '').strip() or _DEFAULT_SUPPORT_WHATSAPP_DISPLAY


def support_whatsapp_url() -> str:
    return (getattr(settings, 'SUPPORT_WHATSAPP_URL', '') or '').strip() or _DEFAULT_SUPPORT_WHATSAPP_URL


def support_context() -> dict:
    """Template variables for email footers / help sections."""
    return {
        'support_contact_email': support_contact_email(),
        'support_whatsapp_display': support_whatsapp_display(),
        'support_whatsapp_url': support_whatsapp_url(),
    }
