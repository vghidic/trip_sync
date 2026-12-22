from datetime import date, datetime
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from trips.models import (
    ActivityProposal,
    Destination,
    Itinerary,
    ItineraryItem,
    ProposalStatus,
    ReadOnlyShareLink,
    Trip,
    TripParticipant,
)
from web.db_context import create_share_token, token_hash


class ItinerarySharingTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username='ana@example.com',
            email='ana@example.com',
            password='a-long-secret-1',
        )
        self.trip = Trip.objects.create(
            name='Lisbon weekend',
            organizer=self.user,
            departure_date=date(2027, 4, 12),
            return_date=date(2027, 4, 14),
            budget_per_person=Decimal('500.00'),
            currency='EUR',
        )
        self.member = get_user_model().objects.create_user(
            username='bogdan@example.com',
            email='bogdan@example.com',
            password='a-long-secret-2',
        )
        TripParticipant.objects.create(trip=self.trip, user=self.member)
        self.destination = Destination.objects.create(
            trip=self.trip,
            city='Lisbon',
            country='Portugal',
            created_by=self.user,
            status=ProposalStatus.APPROVED,
        )
        self.trip.final_destination = self.destination
        self.trip.save(update_fields=['final_destination'])
        self.itinerary = Itinerary.objects.create(
            destination=self.destination,
            approved_at=timezone.now(),
            approved_by=self.user,
        )
        for day, name in (
            (date(2027, 4, 12), 'Alfama walk'),
            (date(2027, 4, 13), 'Tile workshop'),
        ):
            activity = ActivityProposal.objects.create(
                destination=self.destination,
                proposed_by=self.user,
                name=name,
                description=f'Description for {name}.',
                estimated_cost=Decimal('120.00'),
                duration_minutes=90,
                start_at=timezone.make_aware(datetime.combine(day, datetime.min.time())),
                status=ProposalStatus.APPROVED,
            )
            ItineraryItem.objects.create(
                itinerary=self.itinerary,
                activity=activity,
                start_at=activity.start_at,
                duration_minutes=activity.duration_minutes,
            )
        self.client.force_login(self.user)
        self.manage_url = reverse('web:share_manage', args=[self.trip.slug])

    def create_link(self):
        response = self.client.post(self.manage_url, {'action': 'new_link'})
        self.assertEqual(response.status_code, 200)
        return response.context['share']['token']

    def test_member_can_create_and_copy_a_one_time_read_only_link(self):
        response = self.client.get(self.manage_url)
        self.assertTrue(response.context['share']['can_share'])
        self.assertFalse(response.context['share']['active'])

        response = self.client.post(self.manage_url, {'action': 'new_link'})

        self.assertEqual(response.status_code, 200)
        token = response.context['share']['token']
        link = self.trip.read_only_links.get()
        self.assertEqual(link.created_by, self.user)
        self.assertEqual(link.token_hash, token_hash(token))
        self.assertNotEqual(link.token_hash, token)
        self.assertEqual(
            response.context['share']['link'],
            response.wsgi_request.build_absolute_uri(
                reverse('web:share_view', args=[token]),
            ),
        )

        visitor_response = self.client.get(
            reverse('web:share_view', args=[token]),
        )
        self.assertContains(visitor_response, 'Alfama walk')
        self.assertContains(visitor_response, 'Tile workshop')
        self.assertNotContains(visitor_response, '120.00')
        self.assertNotContains(visitor_response, 'Votes')
        self.assertNotContains(visitor_response, 'Expenses')

        later_response = self.client.get(self.manage_url)
        self.assertTrue(later_response.context['share']['active'])
        self.assertNotContains(later_response, token)

    def test_any_trip_member_can_create_a_share_link(self):
        self.client.force_login(self.member)

        self.create_link()

        self.assertEqual(
            self.trip.read_only_links.get().created_by,
            self.member,
        )

    def test_replacing_a_link_revokes_the_previous_link(self):
        old_token = self.create_link()
        new_token = self.create_link()

        self.assertNotEqual(old_token, new_token)
        self.assertEqual(
            self.trip.read_only_links.filter(revoked_at__isnull=True).count(),
            1,
        )
        self.assertRedirects(
            self.client.get(reverse('web:share_view', args=[old_token])),
            reverse('web:share_expired'),
            fetch_redirect_response=False,
        )
        self.assertContains(
            self.client.get(reverse('web:share_view', args=[new_token])),
            'Alfama walk',
        )

    def test_member_can_revoke_a_link_without_replacing_it(self):
        token = self.create_link()
        link = self.trip.read_only_links.get()

        response = self.client.post(self.manage_url, {'action': 'revoke'})

        link.refresh_from_db()
        self.assertIsNotNone(link.revoked_at)
        self.assertFalse(response.context['share']['active'])
        self.assertRedirects(
            self.client.get(reverse('web:share_view', args=[token])),
            reverse('web:share_expired'),
            fetch_redirect_response=False,
        )

    def test_sharing_requires_an_approved_nonempty_itinerary(self):
        self.itinerary.approved_at = None
        self.itinerary.save(update_fields=['approved_at'])

        response = self.client.post(self.manage_url, {'action': 'new_link'})

        self.assertFalse(response.context['share']['can_share'])
        self.assertFalse(ReadOnlyShareLink.objects.exists())
        token = create_share_token(self.trip, self.user)
        self.assertRedirects(
            self.client.get(reverse('web:share_view', args=[token])),
            reverse('web:share_expired'),
            fetch_redirect_response=False,
        )
