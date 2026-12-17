"""Explicit child-first deletes.

Event.artist, Ticket.event, Ticket.seller, Offer.ticket, Offer.buyer and
PayMeWebhookIdempotency.order use on_delete=PROTECT, so deleting a parent no longer
silently cascades. Maintenance code that really means to remove a subtree must go
through these helpers (children first, in the right order).
"""
from users.models import Artist, Event, Offer, Order, PayMeWebhookIdempotency, Ticket


def delete_tickets(ticket_qs):
    """Delete tickets and the offers that reference them."""
    ids = list(ticket_qs.values_list('pk', flat=True))
    Offer.objects.filter(ticket_id__in=ids).delete()
    return Ticket.objects.filter(pk__in=ids).delete()


def delete_events(event_qs):
    """Delete events plus their tickets (and those tickets' offers)."""
    ids = list(event_qs.values_list('pk', flat=True))
    delete_tickets(Ticket.objects.filter(event_id__in=ids))
    return Event.objects.filter(pk__in=ids).delete()


def delete_artists(artist_qs):
    """Delete artists plus their events, tickets and offers."""
    ids = list(artist_qs.values_list('pk', flat=True))
    delete_events(Event.objects.filter(artist_id__in=ids))
    return Artist.objects.filter(pk__in=ids).delete()


def delete_orders(order_qs):
    """Delete orders plus their PayMe idempotency rows (SellerPayout stays PROTECT)."""
    ids = list(order_qs.values_list('pk', flat=True))
    PayMeWebhookIdempotency.objects.filter(order_id__in=ids).delete()
    return Order.objects.filter(pk__in=ids).delete()
