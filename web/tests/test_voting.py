"""Tests for destination votes and activity scores."""

from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from trips.models import (
    ActivityProposal,
    ActivityScore,
    Destination,
    DestinationVote,
    ProposalStatus,
    Trip,
    TripParticipant,
)


class VoteTests(TestCase):
    def setUp(self):
        self.organizer = get_user_model().objects.create_user(
            username='ana@example.com',
            email='ana@example.com',
            password='a-long-secret-1',
        )
        self.client.force_login(self.organizer)
        departure = timezone.localdate() + timedelta(days=10)
        self.trip = Trip.objects.create(
            name='Lisabona',
            organizer=self.organizer,
            departure_date=departure,
            return_date=departure + timedelta(days=3),
            budget_per_person=Decimal('500.00'),
            currency='RON',
        )
        self.destination = Destination.objects.create(
            trip=self.trip,
            city='Lisbon',
            country='Portugal',
            created_by=self.organizer,
            # Only approved proposals can be voted on (SCRUM-18, SCRUM-19).
            status=ProposalStatus.APPROVED,
        )
        self.activity = ActivityProposal.objects.create(
            destination=self.destination,
            proposed_by=self.organizer,
            name='Museum visit',
            estimated_cost=Decimal('20.00'),
            duration_minutes=90,
            start_at=timezone.now(),
            status=ProposalStatus.APPROVED,
        )
        self.destination_url = reverse(
            'web:decision',
            args=[self.trip.slug, 'destination'],
        )
        self.activity_url = reverse(
            'web:decision',
            args=[self.trip.slug, 'activities'],
        )

    def create_participant(self):
        participant = get_user_model().objects.create_user(
            username='friend@example.com',
            email='friend@example.com',
            password='a-long-secret-2',
        )
        TripParticipant.objects.create(trip=self.trip, user=participant)
        return participant

    def test_destination_vote_is_updated_instead_of_duplicated(self):
        for value in ('yes', 'no'):
            response = self.client.post(
                self.destination_url,
                {
                    'destination': str(self.destination.pk),
                    'value': value,
                },
            )
            self.assertRedirects(
                response,
                self.destination_url,
                fetch_redirect_response=False,
            )

        self.assertEqual(DestinationVote.objects.count(), 1)
        self.assertFalse(DestinationVote.objects.get().value)
        self.assertContains(self.client.get(self.destination_url), 'destination')

    def test_organizer_can_see_every_destination_vote(self):
        participant = self.create_participant()
        self.client.post(
            self.destination_url,
            {
                'destination': str(self.destination.pk),
                'value': 'yes',
            },
        )
        self.client.force_login(participant)
        self.client.post(
            self.destination_url,
            {
                'destination': str(self.destination.pk),
                'value': 'no',
            },
        )
        participant_response = self.client.get(self.destination_url)
        self.assertNotContains(participant_response, 'All votes:')
        self.assertNotContains(participant_response, 'ana@example.com: Yes')

        self.client.force_login(self.organizer)
        response = self.client.get(self.destination_url)

        self.assertEqual(DestinationVote.objects.count(), 2)
        self.assertContains(response, 'All votes:')
        ballots = response.context['decision']['options'][0]['ballots']
        self.assertEqual(
            {(ballot['name'], ballot['value']) for ballot in ballots},
            {('ana@example.com', 'Yes'), ('friend@example.com', 'No')},
        )

    def test_activity_score_can_be_changed_and_organizer_sees_all_scores(self):
        participant = self.create_participant()
        for score in ('2', '4'):
            self.client.post(
                self.activity_url,
                {
                    'activity': str(self.activity.pk),
                    'score': score,
                },
            )
        self.client.force_login(participant)
        self.client.post(
            self.activity_url,
            {
                'activity': str(self.activity.pk),
                'score': '5',
            },
        )

        self.client.force_login(self.organizer)
        response = self.client.get(self.activity_url)

        self.assertContains(response, 'activity')
        self.assertEqual(ActivityScore.objects.count(), 2)
        self.assertEqual(
            ActivityScore.objects.get(user=self.organizer).score,
            4,
        )
        option = response.context['decision']['options'][0]
        self.assertEqual(option['score'], '4.5')
        self.assertEqual(
            {(ballot['name'], ballot['score']) for ballot in option['ballots']},
            {('ana@example.com', 4), ('friend@example.com', 5)},
        )

    def test_invalid_score_and_non_member_vote_are_rejected(self):
        response = self.client.post(
            self.activity_url,
            {
                'activity': str(self.activity.pk),
                'score': '6',
            },
        )
        self.assertRedirects(
            response,
            self.activity_url,
            fetch_redirect_response=False,
        )
        self.assertFalse(ActivityScore.objects.exists())

        outsider = get_user_model().objects.create_user(
            username='outsider@example.com',
            email='outsider@example.com',
            password='a-long-secret-3',
        )
        self.client.force_login(outsider)
        response = self.client.post(
            self.destination_url,
            {
                'destination': str(self.destination.pk),
                'value': 'yes',
            },
        )
        self.assertEqual(response.status_code, 404)
        self.assertFalse(DestinationVote.objects.exists())

    def test_closed_voting_prevents_new_or_changed_votes(self):
        self.client.post(
            self.destination_url,
            {
                'destination': str(self.destination.pk),
                'value': 'yes',
            },
        )
        self.client.post(
            self.activity_url,
            {
                'activity': str(self.activity.pk),
                'score': '4',
            },
        )
        self.trip.voting_closed_at = timezone.now()
        self.trip.save(update_fields=['voting_closed_at'])

        self.client.post(
            self.destination_url,
            {
                'destination': str(self.destination.pk),
                'value': 'no',
            },
        )
        self.client.post(
            self.activity_url,
            {
                'activity': str(self.activity.pk),
                'score': '1',
            },
        )

        self.assertEqual(DestinationVote.objects.count(), 1)
        self.assertTrue(DestinationVote.objects.get().value)
        self.assertEqual(ActivityScore.objects.count(), 1)
        self.assertEqual(ActivityScore.objects.get().score, 4)

    def test_only_organizer_can_close_voting(self):
        participant = self.create_participant()
        close_url = reverse(
            'web:close_vote',
            args=[self.trip.slug, 'activities'],
        )
        self.client.force_login(participant)
        self.assertEqual(self.client.post(close_url).status_code, 404)

        self.client.force_login(self.organizer)
        response = self.client.post(close_url)

        self.assertRedirects(
            response,
            reverse('web:decisions', args=[self.trip.slug]),
            fetch_redirect_response=False,
        )
        self.trip.refresh_from_db()
        self.assertIsNotNone(self.trip.voting_closed_at)


class FinalDestinationTests(TestCase):
    """R-13: the most voted destination wins; the organizer breaks a tie."""

    def setUp(self):
        self.organizer = get_user_model().objects.create_user(
            username='ana@example.com',
            email='ana@example.com',
            password='a-long-secret-1',
        )
        self.member = get_user_model().objects.create_user(
            username='friend@example.com',
            email='friend@example.com',
            password='a-long-secret-2',
        )
        departure = timezone.localdate() + timedelta(days=10)
        self.trip = Trip.objects.create(
            name='Lisabona',
            organizer=self.organizer,
            departure_date=departure,
            return_date=departure + timedelta(days=3),
            budget_per_person=Decimal('500.00'),
            currency='RON',
        )
        TripParticipant.objects.get_or_create(trip=self.trip, user=self.organizer)
        TripParticipant.objects.create(trip=self.trip, user=self.member)
        self.lisbon = self.destination('Lisbon')
        self.porto = self.destination('Porto')
        self.close_url = reverse('web:close_vote', args=[self.trip.slug, 'activities'])
        self.choose_url = reverse('web:choose_destination', args=[self.trip.slug])
        self.client.force_login(self.organizer)

    def destination(self, city):
        return Destination.objects.create(
            trip=self.trip,
            city=city,
            country='Portugal',
            created_by=self.organizer,
            status=ProposalStatus.APPROVED,
        )

    def vote(self, user, destination, value=True):
        DestinationVote.objects.create(destination=destination, user=user, value=value)

    def test_closing_voting_picks_the_most_voted_destination(self):
        self.vote(self.organizer, self.porto)
        self.vote(self.member, self.porto)
        self.vote(self.member, self.lisbon, value=False)

        self.client.post(self.close_url)

        self.trip.refresh_from_db()
        self.assertEqual(self.trip.final_destination, self.porto)

    def test_a_tie_is_left_to_the_organizer(self):
        self.vote(self.organizer, self.porto)
        self.vote(self.member, self.lisbon)

        self.client.post(self.close_url)

        self.trip.refresh_from_db()
        self.assertIsNone(self.trip.final_destination)
        response = self.client.get(
            reverse('web:decision', args=[self.trip.slug, 'destination']),
        )
        self.assertContains(response, 'Choose as final destination', count=2)

        response = self.client.post(self.choose_url, {'destination': self.lisbon.pk})

        self.assertRedirects(
            response,
            reverse('planner:itinerary', args=[self.trip.slug]),
            fetch_redirect_response=False,
        )
        self.trip.refresh_from_db()
        self.assertEqual(self.trip.final_destination, self.lisbon)

    def test_the_organizer_cannot_pick_a_destination_with_fewer_votes(self):
        self.vote(self.organizer, self.porto)
        self.trip.voting_closed_at = timezone.now()
        self.trip.save(update_fields=['voting_closed_at'])

        self.client.post(self.choose_url, {'destination': self.lisbon.pk})

        self.trip.refresh_from_db()
        self.assertIsNone(self.trip.final_destination)

    def test_choosing_needs_closed_voting_and_the_organizer(self):
        self.client.post(self.choose_url, {'destination': self.lisbon.pk})
        self.trip.refresh_from_db()
        self.assertIsNone(self.trip.final_destination)

        self.trip.voting_closed_at = timezone.now()
        self.trip.save(update_fields=['voting_closed_at'])
        self.client.force_login(self.member)
        response = self.client.post(self.choose_url, {'destination': self.lisbon.pk})

        self.assertEqual(response.status_code, 404)
        self.trip.refresh_from_db()
        self.assertIsNone(self.trip.final_destination)
