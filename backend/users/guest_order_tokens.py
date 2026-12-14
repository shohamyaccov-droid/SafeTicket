"""
Signed token proving a guest holds the checkout response/email for one order.
Binds order id + guest email; ``?email=`` and the sequential order id alone are not enough.
"""
from __future__ import annotations

import secrets

from django.core import signing

_GUEST_ORDER_SALT = 'guest-order'
_MAX_AGE_SECONDS = 60 * 60 * 24 * 30  # 30 days


def build_guest_order_token(order_id: int, email: str) -> str:
    payload = {'o': int(order_id), 'e': (email or '').strip().lower()}
    return signing.dumps(payload, salt=_GUEST_ORDER_SALT)


def verify_guest_order_token(token: str, order_id: int, email: str) -> bool:
    raw = str(token or '').strip()
    expected_email = (email or '').strip().lower()
    if not raw or not expected_email:
        return False
    try:
        data = signing.loads(raw, salt=_GUEST_ORDER_SALT, max_age=_MAX_AGE_SECONDS)
        if not isinstance(data, dict):
            return False
        if int(data.get('o')) != int(order_id):
            return False
        return secrets.compare_digest(str(data.get('e') or ''), expected_email)
    except (signing.BadSignature, signing.SignatureExpired, TypeError, ValueError):
        return False
