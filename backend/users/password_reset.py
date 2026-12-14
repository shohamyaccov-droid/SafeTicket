"""Forgot-password flow: generic request endpoint + token confirm endpoint."""
import logging
import threading

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.tokens import default_token_generator
from django.core.exceptions import ValidationError as DjangoValidationError
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes, throttle_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from .notifications import notify_password_reset
from .throttles import (
    PasswordResetConfirmScopedThrottle,
    PasswordResetEmailScopedThrottle,
    PasswordResetScopedThrottle,
)

logger = logging.getLogger(__name__)

GENERIC_RESET_MESSAGE = 'אם קיים חשבון עם כתובת האימייל הזו, שלחנו אליה הוראות לאיפוס הסיסמה.'
INVALID_LINK_MESSAGE = 'קישור האיפוס אינו תקין או שפג תוקפו. אפשר לבקש קישור חדש.'


def _frontend_origin() -> str:
    return (getattr(settings, 'FRONTEND_ORIGIN', '') or '').strip().rstrip('/')


def _send_reset_email(user) -> None:
    uid = urlsafe_base64_encode(force_bytes(user.pk))
    token = default_token_generator.make_token(user)
    notify_password_reset(user, f'{_frontend_origin()}/reset-password/{uid}/{token}')


def _dispatch_reset_email(user) -> None:
    """Send off the request thread (outside tests) so response time does not reveal the account."""
    if getattr(settings, 'TESTING', False):
        _send_reset_email(user)
        return

    def _run():
        try:
            _send_reset_email(user)
        except Exception:
            logger.error('password reset email crashed user_id=%s', user.pk, exc_info=True)

    threading.Thread(target=_run, name='tradetix-password-reset', daemon=True).start()


@api_view(['POST'])
@permission_classes([AllowAny])
@throttle_classes([PasswordResetScopedThrottle, PasswordResetEmailScopedThrottle])
def password_reset_request(request):
    """POST /api/users/password-reset/ {email} — always the same 200 response."""
    email = str(request.data.get('email') or '').strip()[:254]
    if email and '@' in email:
        User = get_user_model()
        for user in User.objects.filter(email__iexact=email, is_active=True)[:3]:
            try:
                _dispatch_reset_email(user)
            except Exception:
                logger.error('password reset dispatch failed user_id=%s', user.pk, exc_info=True)
    return Response({'message': GENERIC_RESET_MESSAGE}, status=status.HTTP_200_OK)


def _blacklist_outstanding_tokens(user) -> None:
    try:
        from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken
    except Exception:
        return
    for outstanding in OutstandingToken.objects.filter(user=user):
        BlacklistedToken.objects.get_or_create(token=outstanding)


def _clear_login_lockout(user) -> None:
    """Drop the per-account login failure counters (by username and email) after a reset."""
    from django.core.cache import cache

    from .views import _login_fail_key

    idents = {
        str(getattr(user, field, '') or '').strip()
        for field in (getattr(user, 'USERNAME_FIELD', 'username'), 'username', 'email')
    }
    cache.delete_many([_login_fail_key(i) for i in idents if i])


@api_view(['POST'])
@permission_classes([AllowAny])
@throttle_classes([PasswordResetConfirmScopedThrottle])
def password_reset_confirm(request):
    """POST /api/users/password-reset/confirm/ {uid, token, new_password, new_password2}."""
    uid = str(request.data.get('uid') or '').strip()
    token = str(request.data.get('token') or '').strip()
    new_password = request.data.get('new_password')
    new_password2 = request.data.get('new_password2')

    user = None
    try:
        user = get_user_model().objects.filter(pk=urlsafe_base64_decode(uid).decode(), is_active=True).first()
    except (TypeError, ValueError, OverflowError, UnicodeDecodeError):
        user = None
    if user is None or not token or not default_token_generator.check_token(user, token):
        return Response(
            {'error': INVALID_LINK_MESSAGE, 'code': 'invalid_token'},
            status=status.HTTP_400_BAD_REQUEST,
        )

    errors = {}
    if not isinstance(new_password, str) or not new_password:
        errors['new_password'] = ['נא להזין סיסמה חדשה.']
    else:
        try:
            validate_password(new_password, user=user)
        except DjangoValidationError as exc:
            errors['new_password'] = list(exc.messages)
        if new_password != new_password2:
            errors['new_password2'] = ['הסיסמאות אינן תואמות.']
    if errors:
        return Response(errors, status=status.HTTP_400_BAD_REQUEST)

    user.set_password(new_password)
    user.save(update_fields=['password'])
    _blacklist_outstanding_tokens(user)
    _clear_login_lockout(user)
    return Response({'message': 'הסיסמה עודכנה בהצלחה. אפשר להתחבר עם הסיסמה החדשה.'})
