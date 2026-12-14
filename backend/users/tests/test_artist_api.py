
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from users.models import Artist, Event, Ticket, User


class ArtistListApiTests(TestCase):
    def test_artist_list_includes_zero_inventory_artists(self):
        Artist.objects.create(name='Zero Inventory Artist', category='standup')

        res = APIClient().get('/api/users/artists/')

        self.assertEqual(res.status_code, 200, res.content)
        payload = res.data if isinstance(res.data, list) else res.data.get('results', [])
        row = next((item for item in payload if item['name'] == 'Zero Inventory Artist'), None)
        self.assertIsNotNone(row)
        self.assertEqual(row['total_tickets_count'], 0)
        self.assertEqual(row['category'], 'standup')

    def test_artist_list_orders_active_inventory_before_empty_artists(self):
        seller = User.objects.create_user(
            username='artist_sort_seller',
            email='artist-sort-seller@example.test',
            password='pass-12345',
            role='seller',
        )
        empty_artist = Artist.objects.create(name='AAA Empty Artist')
        active_artist = Artist.objects.create(name='ZZZ Active Artist')
        event = Event.objects.create(
            name='Active Artist Show',
            artist=active_artist,
            date=timezone.now() + timezone.timedelta(days=14),
            venue='היכל מנורה מבטחים',
            city='Tel Aviv',
            country='IL',
            category='concert',
        )
        Ticket.objects.create(
            seller=seller,
            event=event,
            event_name=event.name,
            event_date=event.date,
            venue=event.venue,
            original_price='100.00',
            asking_price='100.00',
            available_quantity=1,
            status='active',
            verification_status='מאומת',
            pdf_file='tickets/artist-sort.pdf',
        )

        res = APIClient().get('/api/users/artists/')

        self.assertEqual(res.status_code, 200, res.content)
        payload = res.data if isinstance(res.data, list) else res.data.get('results', [])
        names = [item['name'] for item in payload]
        self.assertLess(names.index(active_artist.name), names.index(empty_artist.name))

    def test_artist_list_does_not_count_past_event_inventory_as_active(self):
        seller = User.objects.create_user(
            username='past_artist_seller',
            email='past-artist-seller@example.test',
            password='pass-12345',
            role='seller',
        )
        artist = Artist.objects.create(name='Past Inventory Artist')
        past_event = Event.objects.create(
            name='Past Artist Show',
            artist=artist,
            date=timezone.now() - timezone.timedelta(days=3),
            venue='היכל מנורה מבטחים',
            city='Tel Aviv',
            country='IL',
            category='concert',
        )
        Ticket.objects.create(
            seller=seller,
            event=past_event,
            event_name=past_event.name,
            event_date=past_event.date,
            venue=past_event.venue,
            original_price='100.00',
            asking_price='100.00',
            available_quantity=1,
            status='active',
            verification_status='מאומת',
            pdf_file='tickets/past-artist.pdf',
        )

        res = APIClient().get('/api/users/artists/')

        self.assertEqual(res.status_code, 200, res.content)
        payload = res.data if isinstance(res.data, list) else res.data.get('results', [])
        row = next((item for item in payload if item['name'] == artist.name), None)
        self.assertIsNotNone(row)
        self.assertEqual(row['total_tickets_count'], 0)

    def test_artist_list_excludes_international_artists(self):
        Artist.objects.create(name='Local Artist')
        Artist.objects.create(name='Taylor Swift', is_international=True)

        res = APIClient().get('/api/users/artists/')

        self.assertEqual(res.status_code, 200, res.content)
        payload = res.data if isinstance(res.data, list) else res.data.get('results', [])
        names = [item['name'] for item in payload]
        self.assertIn('Local Artist', names)
        self.assertNotIn('Taylor Swift', names)

    def test_artist_list_sorts_by_ordering_priority_desc(self):
        low = Artist.objects.create(name='Priority Low', ordering_priority=1)
        high = Artist.objects.create(name='Priority High', ordering_priority=50)
        Event.objects.create(
            name='High Show',
            artist=high,
            date=timezone.now() + timezone.timedelta(days=10),
            venue='היכל מנורה מבטחים',
            city='Tel Aviv',
            country='IL',
            category='concert',
            status='פעיל',
        )
        Event.objects.create(
            name='Low Show',
            artist=low,
            date=timezone.now() + timezone.timedelta(days=10),
            venue='היכל מנורה מבטחים',
            city='Tel Aviv',
            country='IL',
            category='concert',
            status='פעיל',
        )
        res = APIClient().get('/api/users/artists/?recommended=1')
        self.assertEqual(res.status_code, 200, res.content)
        payload = res.data if isinstance(res.data, list) else res.data.get('results', [])
        names = [item['name'] for item in payload]
        self.assertLess(names.index(high.name), names.index(low.name))

    def test_recommended_artist_list_excludes_empty_and_past_only_artists(self):
        seller = User.objects.create_user(
            username='recommended_seller',
            email='recommended-seller@example.test',
            password='pass-12345',
            role='seller',
        )
        empty_artist = Artist.objects.create(name='Empty Recommended Artist')
        past_artist = Artist.objects.create(name='Past Recommended Artist')
        future_artist = Artist.objects.create(name='Future Recommended Artist')
        ticket_artist = Artist.objects.create(name='Ticket Recommended Artist')
        past_event = Event.objects.create(
            name='Past Recommended Show',
            artist=past_artist,
            date=timezone.now() - timezone.timedelta(days=3),
            venue='היכל מנורה מבטחים',
            city='Tel Aviv',
            country='IL',
            category='concert',
        )
        future_event = Event.objects.create(
            name='Future Recommended Show',
            artist=future_artist,
            date=timezone.now() + timezone.timedelta(days=12),
            venue='היכל מנורה מבטחים',
            city='Tel Aviv',
            country='IL',
            category='concert',
        )
        ticket_event = Event.objects.create(
            name='Ticket Recommended Show',
            artist=ticket_artist,
            date=timezone.now() + timezone.timedelta(days=20),
            venue='היכל מנורה מבטחים',
            city='Tel Aviv',
            country='IL',
            category='concert',
        )
        for event, pdf_name in (
            (past_event, 'past-recommended.pdf'),
            (ticket_event, 'ticket-recommended.pdf'),
        ):
            Ticket.objects.create(
                seller=seller,
                event=event,
                event_name=event.name,
                event_date=event.date,
                venue=event.venue,
                original_price='100.00',
                asking_price='100.00',
                available_quantity=1,
                status='active',
                verification_status='מאומת',
                pdf_file=f'tickets/{pdf_name}',
            )

        res = APIClient().get('/api/users/artists/?recommended=1')

        self.assertEqual(res.status_code, 200, res.content)
        payload = res.data if isinstance(res.data, list) else res.data.get('results', [])
        names = [item['name'] for item in payload]
        self.assertNotIn(empty_artist.name, names)
        self.assertNotIn(past_artist.name, names)
        self.assertIn(future_artist.name, names)
        self.assertIn(ticket_artist.name, names)

    def test_recommended_artist_list_excludes_past_only_inventory(self):
        seller = User.objects.create_user(
            username='past_inventory_seller',
            email='past-inventory-seller@example.test',
            password='pass-12345',
            role='seller',
        )
        past_only_artist = Artist.objects.create(name='Past Inventory Artist')
        past_event = Event.objects.create(
            name='Past Inventory Show',
            artist=past_only_artist,
            date=timezone.now() - timezone.timedelta(days=5),
            venue='היכל מנורה מבטחים',
            city='Tel Aviv',
            country='IL',
            category='concert',
            status='פעיל',
        )
        Ticket.objects.create(
            seller=seller,
            event=past_event,
            event_name=past_event.name,
            event_date=past_event.date,
            venue=past_event.venue,
            original_price='100.00',
            asking_price='100.00',
            available_quantity=1,
            status='active',
            verification_status='מאומת',
            pdf_file='tickets/past-inventory.pdf',
        )

        res = APIClient().get('/api/users/artists/?recommended=1')

        self.assertEqual(res.status_code, 200, res.content)
        payload = res.data if isinstance(res.data, list) else res.data.get('results', [])
        names = [item['name'] for item in payload]
        self.assertNotIn(past_only_artist.name, names)

    def test_recommended_artist_list_excludes_checkout_test_artists(self):
        visible_artist = Artist.objects.create(name='עומר אדם', category='music')
        hidden_artists = (
            Artist.objects.create(name='אמן בדיקת Checkout א', category='music'),
            Artist.objects.create(name='אמן בדיקת Checkout ב', category='music'),
            Artist.objects.create(name='א Checkout אמן בדיקת', category='music'),
            Artist.objects.create(name='ב Checkout אמן בדיקת', category='music'),
            Artist.objects.create(name='Demo checkout bot artist', category='music'),
        )

        Event.objects.create(
            name='Visible Future Show',
            artist=visible_artist,
            date=timezone.now() + timezone.timedelta(days=14),
            venue='היכל מנורה מבטחים',
            city='Tel Aviv',
            country='IL',
            category='concert',
            status='פעיל',
        )
        for idx, artist in enumerate(hidden_artists, start=1):
            Event.objects.create(
                name=f'Hidden Checkout Show {idx}',
                artist=artist,
                date=timezone.now() + timezone.timedelta(days=14),
                venue='היכל מנורה מבטחים',
                city='Tel Aviv',
                country='IL',
                category='concert',
                status='פעיל',
            )

        res = APIClient().get('/api/users/artists/?recommended=1')

        self.assertEqual(res.status_code, 200, res.content)
        payload = res.data if isinstance(res.data, list) else res.data.get('results', [])
        names = [item['name'] for item in payload]
        self.assertIn('עומר אדם', names)
        self.assertNotIn('אמן בדיקת Checkout א', names)
        self.assertNotIn('אמן בדיקת Checkout ב', names)
        self.assertNotIn('א Checkout אמן בדיקת', names)
        self.assertNotIn('ב Checkout אמן בדיקת', names)
        self.assertNotIn('Demo checkout bot artist', names)


class ArtistSellListApiTests(TestCase):
    def test_for_sell_includes_festival_artist_with_late_year_event(self):
        artist = Artist.objects.create(name='NEXT', category='music')
        Event.objects.create(
            name='NEXT 2026 - Ramat Gan',
            artist=artist,
            date=timezone.now() + timezone.timedelta(days=200),  # late-year, always in the future
            venue='אצטדיון רמת גן',
            city='רמת גן',
            country='IL',
            category='festival',
            status='פעיל',
        )

        res = APIClient().get('/api/users/artists/?for_sell=1')

        self.assertEqual(res.status_code, 200, res.content)
        self.assertIsInstance(res.data, list)
        names = [item['name'] for item in res.data]
        self.assertIn('NEXT', names)

    def test_for_sell_artists_accepts_concert_festival_category_query(self):
        artist = Artist.objects.create(name='NEXT Query', category='music')
        Event.objects.create(
            name='NEXT 2026 query',
            artist=artist,
            date=timezone.now() + timezone.timedelta(days=200),  # late-year, always in the future
            venue='אצטדיון רמת גן',
            city='רמת גן',
            country='IL',
            category='festival',
            status='פעיל',
        )
        res = APIClient().get(
            '/api/users/artists/?for_sell=1&category=concert,festival&page=1&page_size=500'
        )
        self.assertEqual(res.status_code, 200, res.content)
        self.assertIsInstance(res.data, list)
        self.assertIn('NEXT Query', [item['name'] for item in res.data])

    def test_for_sell_artist_list_is_not_paginated(self):
        now = timezone.now() + timezone.timedelta(days=40)
        for idx in range(25):
            artist = Artist.objects.create(name=f'Sell Artist {idx:02d}')
            Event.objects.create(
                name=f'Show {idx}',
                artist=artist,
                date=now,
                venue='היכל מנורה מבטחים',
                city='Tel Aviv',
                country='IL',
                category='concert',
                status='פעיל',
            )

        res = APIClient().get('/api/users/artists/?for_sell=1')

        self.assertEqual(res.status_code, 200, res.content)
        self.assertIsInstance(res.data, list)
        self.assertGreaterEqual(len(res.data), 25)


class EventListApiTests(TestCase):
    def test_event_list_orders_active_inventory_before_empty_events(self):
        seller = User.objects.create_user(
            username='event_sort_seller',
            email='event-sort-seller@example.test',
            password='pass-12345',
            role='seller',
        )
        artist = Artist.objects.create(name='Event Sort Artist')
        empty_event = Event.objects.create(
            name='AAA Empty Event',
            artist=artist,
            date=timezone.now() + timezone.timedelta(days=7),
            venue='היכל מנורה מבטחים',
            city='Tel Aviv',
            country='IL',
            category='concert',
        )
        active_event = Event.objects.create(
            name='ZZZ Active Event',
            artist=artist,
            date=timezone.now() + timezone.timedelta(days=30),
            venue='היכל מנורה מבטחים',
            city='Tel Aviv',
            country='IL',
            category='concert',
        )
        Ticket.objects.create(
            seller=seller,
            event=active_event,
            event_name=active_event.name,
            event_date=active_event.date,
            venue=active_event.venue,
            original_price='100.00',
            asking_price='100.00',
            available_quantity=1,
            status='active',
            verification_status='מאומת',
            pdf_file='tickets/event-sort.pdf',
        )

        res = APIClient().get('/api/users/events/')

        self.assertEqual(res.status_code, 200, res.content)
        payload = res.data if isinstance(res.data, list) else res.data.get('results', [])
        names = [item['name'] for item in payload]
        self.assertLess(names.index(active_event.name), names.index(empty_event.name))

    def test_event_list_excludes_international_artists(self):
        local_artist = Artist.objects.create(name='Local Event Artist')
        international_artist = Artist.objects.create(name='Bruno Mars', is_international=True)
        local_event = Event.objects.create(
            name='Local Event',
            artist=local_artist,
            date=timezone.now() + timezone.timedelta(days=7),
            venue='היכל מנורה מבטחים',
            city='Tel Aviv',
            country='IL',
            category='concert',
        )
        Event.objects.create(
            name='International Event',
            artist=international_artist,
            date=timezone.now() + timezone.timedelta(days=7),
            venue='היכל מנורה מבטחים',
            city='Tel Aviv',
            country='IL',
            category='concert',
        )

        res = APIClient().get('/api/users/events/')

        self.assertEqual(res.status_code, 200, res.content)
        payload = res.data if isinstance(res.data, list) else res.data.get('results', [])
        names = [item['name'] for item in payload]
        self.assertIn(local_event.name, names)
        self.assertNotIn('International Event', names)

    def test_for_sell_event_list_includes_events_without_artist(self):
        Event.objects.create(
            name='Orphan Sell Event',
            artist=None,
            date=timezone.now() + timezone.timedelta(days=10),
            venue='היכל מנורה מבטחים',
            city='Tel Aviv',
            country='IL',
            category='concert',
            status='פעיל',
        )
        res = APIClient().get('/api/users/events/?for_sell=1')
        self.assertEqual(res.status_code, 200, res.content)
        payload = res.data if isinstance(res.data, list) else res.data.get('results', [])
        row = next((item for item in payload if item['name'] == 'Orphan Sell Event'), None)
        self.assertIsNotNone(row)
        self.assertEqual(row.get('artist_name') or '', '')

    def test_for_sell_event_list_evaluates_without_join_aggregate(self):
        artist = Artist.objects.create(name='Sell Catalog Artist')
        Event.objects.create(
            name='Sell Catalog Show',
            artist=artist,
            date=timezone.now() + timezone.timedelta(days=21),
            venue='היכל מנורה מבטחים',
            city='Tel Aviv',
            country='IL',
            category='concert',
            status='פעיל',
        )
        res = APIClient().get('/api/users/events/?for_sell=1&page=1&page_size=500')
        self.assertEqual(res.status_code, 200, res.content)
        self.assertIsInstance(res.data, list)
        self.assertTrue(any(item['name'] == 'Sell Catalog Show' for item in res.data))
