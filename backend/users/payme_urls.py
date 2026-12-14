"""URLConf mounted at /api/payments/ — webhook and related PSP routes."""
from django.conf import settings
from django.urls import path

from .grow_views import grow_payment_webhook
from .mock_payment_views import mock_payment_success
from .payme_views import payme_webhook

urlpatterns = [
    path('webhook/', grow_payment_webhook, name='grow_payment_webhook'),
    path('webhook/payme/', payme_webhook, name='payme_webhook'),
]

# Debug-only mock payment. TESTING keeps the route available to the test runner,
# which forces DEBUG=False; the view itself still rejects requests unless DEBUG=True.
if settings.DEBUG or getattr(settings, 'TESTING', False):
    urlpatterns += [
        path('mock-success/', mock_payment_success, name='mock_payment_success'),
    ]
