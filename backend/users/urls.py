from django.urls import path, include
from rest_framework.routers import DefaultRouter

from users.coupon_views import announcement_banner_view, launch_promotion_status_view, pricing_settings_view, validate_coupon
from users.trust_stats import trust_stats_view
from users.offer_admin_views import admin_offers_dashboard
from users.admin_tracking_views import admin_god_mode_dashboard
from users.ga4_views import admin_ga4_behavior, admin_ga4_overview
from .password_reset import password_reset_confirm, password_reset_request
from .payme_views import payme_init_checkout
from .payout_views import admin_payout_mark_paid, admin_payouts_export, admin_payouts_list, user_wallet
from .shabbat import shabbat_status_view
from .views import (
    RegisterView,
    verify_email,
    request_sms_verification,
    CustomTokenObtainPairView,
    CookieTokenRefreshView,
    csrf_token_view,
    logout_view,
    user_profile,
    upgrade_to_seller,
    user_activity,
    order_receipt,
    order_payment_status,
    order_tickets_download,
    update_ticket_price,
    create_order,
    guest_checkout,
    confirm_order_payment,
    cancel_pending_payment,
    payment_simulation,
    TicketViewSet,
    EventViewSet,
    ArtistViewSet,
    OfferViewSet,
    ContactMessageViewSet,
    EventRequestViewSet,
    create_ticket_alert,
    subscribe_ticket_alert,
    unsubscribe_ticket_alert,
    admin_pending_tickets,
    admin_approve_ticket,
    admin_update_ticket_seating,
    admin_reject_ticket,
    admin_dashboard_stats,
    admin_transactions,
    admin_cancel_order,
    track_analytics_event,
)

app_name = 'users'

# Router for ViewSet
router = DefaultRouter()
router.register(r'tickets', TicketViewSet, basename='ticket')
router.register(r'events', EventViewSet, basename='event')
router.register(r'artists', ArtistViewSet, basename='artist')
router.register(r'offers', OfferViewSet, basename='offer')
router.register(r'contact-messages', ContactMessageViewSet, basename='contact-message')
router.register(r'event-requests', EventRequestViewSet, basename='event-request')

urlpatterns = [
    path('csrf/', csrf_token_view, name='csrf_token'),
    path('register/', RegisterView.as_view(), name='register'),
    path('verify-email/', verify_email, name='verify_email'),
    path('sms/request/', request_sms_verification, name='sms_request'),
    path('login/', CustomTokenObtainPairView.as_view(), name='login'),
    path('logout/', logout_view, name='logout'),
    path('password-reset/', password_reset_request, name='password_reset_request'),
    path('password-reset/confirm/', password_reset_confirm, name='password_reset_confirm'),
    path('token/refresh/', CookieTokenRefreshView.as_view(), name='token_refresh'),
    path('profile/', user_profile, name='profile'),
    path('me/upgrade-to-seller/', upgrade_to_seller, name='upgrade_to_seller'),
    path('me/wallet/', user_wallet, name='user_wallet'),
    path('dashboard/', user_activity, name='user_activity'),
    path('orders/<int:order_id>/receipt/', order_receipt, name='order_receipt'),
    path('orders/<int:order_id>/status/', order_payment_status, name='order_payment_status'),
    path('orders/<int:order_id>/tickets/download/', order_tickets_download, name='order_tickets_download'),
    path('tickets/<int:ticket_id>/update-price/', update_ticket_price, name='update_ticket_price'),
    path('payments/simulate/', payment_simulation, name='payment_simulation'),
    path('payments/payme/init/', payme_init_checkout, name='payme_init_checkout'),
    path('shabbat/status/', shabbat_status_view, name='shabbat_status'),
    path('orders/', create_order, name='create_order'),
    path('orders/guest/', guest_checkout, name='guest_checkout'),
    path('orders/<int:order_id>/confirm-payment/', confirm_order_payment, name='confirm_order_payment'),
    path('orders/<int:order_id>/cancel-payment/', cancel_pending_payment, name='cancel_pending_payment'),
    path('alerts/', create_ticket_alert, name='create_ticket_alert'),
    path('alerts/unsubscribe/<str:token>/', unsubscribe_ticket_alert, name='unsubscribe_ticket_alert'),
    path('admin/pending-tickets/', admin_pending_tickets, name='admin_pending_tickets'),
    path('admin/dashboard/stats/', admin_dashboard_stats, name='admin_dashboard_stats'),
    path('admin/transactions/', admin_transactions, name='admin_transactions'),
    path('admin/payouts/', admin_payouts_list, name='admin_payouts_list'),
    path('admin/payouts/export/', admin_payouts_export, name='admin_payouts_export'),
    path('admin/offers/', admin_offers_dashboard, name='admin_offers_dashboard'),
    path('admin/god-mode/', admin_god_mode_dashboard, name='admin_god_mode_dashboard'),
    path('admin/ga4-overview/', admin_ga4_overview, name='admin_ga4_overview'),
    path('admin/ga4-behavior/', admin_ga4_behavior, name='admin_ga4_behavior'),
    path('admin/payouts/<int:payout_id>/mark-paid/', admin_payout_mark_paid, name='admin_payout_mark_paid'),
    path('admin/orders/<int:order_id>/cancel/', admin_cancel_order, name='admin_cancel_order'),
    path('admin/tickets/<int:ticket_id>/approve/', admin_approve_ticket, name='admin_approve_ticket'),
    path('admin/tickets/<int:ticket_id>/seating/', admin_update_ticket_seating, name='admin_update_ticket_seating'),
    path('admin/tickets/<int:ticket_id>/reject/', admin_reject_ticket, name='admin_reject_ticket'),
    path('analytics/track/', track_analytics_event, name='track_analytics_event'),
    path('coupons/validate/', validate_coupon, name='validate_coupon'),
    path('pricing/settings/', pricing_settings_view, name='pricing_settings'),
    path('promotions/launch/', launch_promotion_status_view, name='launch_promotion_status'),
    path('site/announcement-banner/', announcement_banner_view, name='announcement_banner'),
    path('site/trust-stats/', trust_stats_view, name='trust_stats'),
    path('', include(router.urls)),
]
