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
    Trip,
)


class AgreedItineraryTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username='ana@example.com',
            email='ana@example.com',
            password='a-long-secret-1',
        )
        self.trip = Trip.objects.create(
            name='Lisbon days',
            organizer=self.user,
            departure_date=date(2027, 4, 12),
            return_date=date(2027, 4, 14),
            budget_per_person=Decimal('500.00'),
            currency='EUR',
        )
        destination = Destination.objects.create(
            trip=self.trip,
            city='Lisbon',
            country='Portugal',
            created_by=self.user,
            status=ProposalStatus.APPROVED,
        )
        self.trip.final_destination = destination
        self.trip.save(update_fields=['final_destination'])
        itinerary = Itinerary.objects.create(
            destination=destination,
            approved_at=timezone.now(),
            approved_by=self.user,
        )
        for day, name in (
            (date(2027, 4, 12), 'First day activity'),
            (date(2027, 4, 13), 'Second day activity'),
        ):
            activity = ActivityProposal.objects.create(
                destination=destination,
                proposed_by=self.user,
                name=name,
                estimated_cost=Decimal('20.00'),
                duration_minutes=60,
                start_at=timezone.make_aware(datetime.combine(day, datetime.min.time())),
                status=ProposalStatus.APPROVED,
            )
            ItineraryItem.objects.create(
                itinerary=itinerary,
                activity=activity,
                start_at=activity.start_at,
                duration_minutes=activity.duration_minutes,
            )
        self.client.force_login(self.user)
        self.url = reverse('web:itinerary', args=[self.trip.slug])

    def test_all_days_and_activities_are_visible_without_day_tabs(self):
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [
                (day['title'], [entry['title'] for entry in day['entries']])
                for day in response.context['itinerary']['days']
            ],
            [
                ('Monday, April 12', ['First day activity']),
                ('Tuesday, April 13', ['Second day activity']),
            ],
        )
        self.assertContains(response, 'First day activity')
        self.assertContains(response, 'Second day activity')
        self.assertNotContains(response, 'href="?day=')
