"""Tests for trip proposals and decision pages."""

from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from trips.models import (
    ActivityProposal,
    Destination,
    ProposalStatus,
    Trip,
    TripParticipant,
)


class ProposalFormTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username='ana@example.com',
            email='ana@example.com',
            password='a-long-secret-1',
        )
        self.client.force_login(self.user)
        self.departure = timezone.localdate() + timedelta(days=10)
        self.return_date = self.departure + timedelta(days=3)
        self.trip = self.create_trip(self.user, 'Lisabona')
        self.final_destination = self.create_destination(
            self.trip,
            'Lisbon',
            status=ProposalStatus.APPROVED,
        )
        self.trip.final_destination = self.final_destination
        self.trip.save(update_fields=['final_destination'])

    def create_trip(self, organizer, name):
        return Trip.objects.create(
            name=name,
            organizer=organizer,
            departure_date=self.departure,
            return_date=self.return_date,
            budget_per_person=Decimal('500.00'),
            currency='RON',
        )

    def create_destination(self, trip, city, status=ProposalStatus.PROPOSED):
        return Destination.objects.create(
            trip=trip,
            city=city,
            country='Portugal',
            created_by=trip.organizer,
            status=status,
        )

    def proposal_url(self, kind, trip=None):
        return reverse(
            'web:propose',
            args=[(trip or self.trip).slug, kind],
        )

    def test_destination_proposal_is_saved_for_the_current_trip(self):
        response = self.client.post(
            self.proposal_url('destination'),
            {
                'city': 'Porto',
                'country': 'Portugal',
                'description': 'A slower weekend by the river.',
            },
        )

        self.assertRedirects(
            response,
            reverse('web:decisions', args=[self.trip.slug]),
            fetch_redirect_response=False,
        )
        proposal = Destination.objects.get(city='Porto')
        self.assertEqual(proposal.trip, self.trip)
        self.assertEqual(proposal.created_by, self.user)
        self.assertEqual(proposal.status, ProposalStatus.PROPOSED)

    def test_activity_can_target_a_non_final_destination_and_saves_start_time(self):
        other_destination = self.create_destination(self.trip, 'Porto')
        start_at = f'{self.departure.isoformat()}T09:30'

        response = self.client.post(
            self.proposal_url('activity'),
            {
                'destination': str(other_destination.pk),
                'name': 'Riverside walk',
                'estimated_cost': '12.50',
                'duration_minutes': '90',
                'start_at': start_at,
                'description': 'Walk along the river.',
            },
        )

        self.assertRedirects(
            response,
            reverse('web:decisions', args=[self.trip.slug]),
            fetch_redirect_response=False,
        )
        proposal = ActivityProposal.objects.get(name='Riverside walk')
        self.assertEqual(proposal.destination, other_destination)
        self.assertEqual(proposal.proposed_by, self.user)
        self.assertEqual(proposal.estimated_cost, Decimal('12.50'))
        self.assertEqual(proposal.duration_minutes, 90)
        self.assertEqual(proposal.start_at.date(), self.departure)
        self.assertEqual(proposal.start_at.hour, 9)
        self.assertEqual(proposal.status, ProposalStatus.PROPOSED)

    def test_activity_rejects_a_destination_from_another_trip(self):
        other_user = get_user_model().objects.create_user(
            username='other@example.com',
            email='other@example.com',
            password='a-long-secret-2',
        )
        other_trip = self.create_trip(other_user, 'Porto')
        foreign_destination = self.create_destination(other_trip, 'Braga')

        response = self.client.post(
            self.proposal_url('activity'),
            {
                'destination': str(foreign_destination.pk),
                'name': 'Museum',
                'estimated_cost': '10',
                'duration_minutes': '60',
                'start_at': f'{self.departure.isoformat()}T09:30',
                'description': '',
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn('destination', response.context['form'].errors)
        self.assertFalse(ActivityProposal.objects.exists())

    def test_activity_date_must_fall_within_trip_dates(self):
        outside_date = (self.return_date + timedelta(days=1)).isoformat()

        response = self.client.post(
            self.proposal_url('activity'),
            {
                'destination': str(self.final_destination.pk),
                'name': 'Museum',
                'estimated_cost': '10',
                'duration_minutes': '60',
                'start_at': f'{outside_date}T09:30',
                'description': '',
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn('start_at', response.context['form'].errors)
        self.assertFalse(ActivityProposal.objects.exists())

    def test_activity_date_picker_is_limited_to_trip_dates(self):
        response = self.client.get(self.proposal_url('activity'))

        self.assertContains(
            response,
            f'min="{self.departure.isoformat()}T00:00"',
        )
        self.assertContains(
            response,
            f'max="{self.return_date.isoformat()}T23:59"',
        )

    def test_decisions_page_shows_destinations_and_activities_in_separate_columns(self):
        destination = self.create_destination(self.trip, 'Porto')
        ActivityProposal.objects.create(
            destination=destination,
            proposed_by=self.user,
            name='Riverside walk',
            estimated_cost=Decimal('12.50'),
            duration_minutes=90,
            start_at=timezone.now(),
        )

        response = self.client.get(reverse('web:decisions', args=[self.trip.slug]))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Proposed destinations')
        self.assertContains(response, 'Proposed activities')
        self.assertContains(response, 'Porto')
        self.assertContains(response, 'Riverside walk')
        self.assertContains(response, '2</span>')
        self.assertContains(response, 'destinations')
        self.assertContains(response, 'activity')
        self.assertEqual(len(response.context['destinations']), 2)
        self.assertEqual(len(response.context['activities']), 1)

    def test_overview_uses_trip_name_and_shows_both_next_decisions(self):
        response = self.client.get(reverse('web:trip_overview', args=[self.trip.slug]))

        self.assertContains(
            response,
            f'<h1 class="photo__title">{self.trip.name}</h1>',
            html=True,
        )
        self.assertContains(response, 'Choose a destination')
        self.assertContains(response, 'Choose activities')
        self.assertContains(response, 'Lisbon, Portugal is selected.')
        self.assertNotContains(response, 'badge--place photo__chip')

    def test_overview_shows_destination_as_open_when_none_is_selected(self):
        self.trip.final_destination = None
        self.trip.save(update_fields=['final_destination'])

        response = self.client.get(reverse('web:trip_overview', args=[self.trip.slug]))

        self.assertContains(response, '1 destination proposal to consider.')
        self.assertContains(response, 'Choose a destination')
        self.assertContains(response, 'Open')

    def test_non_member_cannot_open_proposal_form(self):
        other_user = get_user_model().objects.create_user(
            username='other@example.com',
            email='other@example.com',
            password='a-long-secret-2',
        )
        self.client.force_login(other_user)

        response = self.client.get(self.proposal_url('destination'))

        self.assertEqual(response.status_code, 404)

    def test_closed_voting_prevents_new_proposals(self):
        self.trip.voting_closed_at = timezone.now()
        self.trip.save(update_fields=['voting_closed_at'])

        response = self.client.post(
            self.proposal_url('destination'),
            {
                'city': 'Porto',
                'country': 'Portugal',
                'description': '',
            },
        )

        self.assertRedirects(
            response,
            reverse('web:decisions', args=[self.trip.slug]),
            fetch_redirect_response=False,
        )
        self.assertFalse(
            Destination.objects.filter(city='Porto').exists(),
        )

    def test_organizer_can_review_saved_proposals_without_deciding_them(self):
        destination = self.create_destination(self.trip, 'Porto')

        response = self.client.get(reverse('web:proposals', args=[self.trip.slug]))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Porto')
        self.assertContains(response, 'Awaiting review')
        self.assertEqual(destination.status, ProposalStatus.PROPOSED)

    def test_non_organizer_cannot_open_proposal_review_queue(self):
        participant = get_user_model().objects.create_user(
            username='friend@example.com',
            email='friend@example.com',
            password='a-long-secret-2',
        )
        TripParticipant.objects.create(trip=self.trip, user=participant)
        self.client.force_login(participant)

        response = self.client.get(reverse('web:proposals', args=[self.trip.slug]))

        self.assertEqual(response.status_code, 404)
