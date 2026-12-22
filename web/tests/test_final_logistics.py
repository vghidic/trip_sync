from datetime import date, datetime, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from trips.models import (
    AccommodationProposal,
    AccommodationVote,
    ActivityProposal,
    Destination,
    Itinerary,
    ItineraryItem,
    ProposalStatus,
    TransferProposal,
    Trip,
    TripParticipant,
)
from web.db_context import create_share_token


class FinalLogisticsSelectionTests(TestCase):
    def setUp(self):
        self.organizer = get_user_model().objects.create_user(
            username='organizer@example.com',
            email='organizer@example.com',
            password='a-long-secret-1',
        )
        departure = timezone.localdate() + timedelta(days=10)
        self.trip = Trip.objects.create(
            name='Lisbon trip',
            organizer=self.organizer,
            departure_date=departure,
            return_date=departure + timedelta(days=3),
            budget_per_person=Decimal('500.00'),
            currency='EUR',
        )
        self.destination = self.make_destination('Lisbon')
        self.trip.final_destination = self.destination
        self.trip.save(update_fields=['final_destination'])
        self.other_destination = self.make_destination('Porto')
        self.stay_one = self.make_stay('Casa Azul', self.destination)
        self.stay_two = self.make_stay('River House', self.destination)
        self.transfer_one = self.make_transfer('Airport van', self.destination)
        self.transfer_two = self.make_transfer('City taxis', self.destination)
        self.other_transfer = self.make_transfer('Porto train', self.other_destination)
        self.client.force_login(self.organizer)

    def make_destination(self, city):
        return Destination.objects.create(
            trip=self.trip,
            city=city,
            country='Portugal',
            created_by=self.organizer,
            status=ProposalStatus.APPROVED,
        )

    def make_member(self, email):
        member = get_user_model().objects.create_user(
            username=email,
            email=email,
            password='a-long-secret-2',
        )
        TripParticipant.objects.create(trip=self.trip, user=member)
        return member

    def make_stay(self, name, destination):
        return AccommodationProposal.objects.create(
            trip=self.trip,
            destination=destination,
            proposed_by=self.organizer,
            name=name,
            estimated_cost=Decimal('700.00'),
            status=ProposalStatus.APPROVED,
        )

    def make_transfer(self, name, destination, status=ProposalStatus.APPROVED):
        return TransferProposal.objects.create(
            trip=self.trip,
            destination=destination,
            proposed_by=self.organizer,
            name=name,
            route=f'Route for {name}',
            estimated_cost=Decimal('45.00'),
            status=status,
        )

    def close_voting(self):
        return self.client.post(
            reverse('web:close_vote', args=[self.trip.slug, 'activities']),
        )

    def vote_stay(self, user, stay):
        AccommodationVote.objects.create(
            trip=self.trip,
            destination=stay.destination,
            accommodation=stay,
            user=user,
        )

    def test_unique_top_stay_is_finalized_when_voting_closes(self):
        member_one = self.make_member('one@example.com')
        member_two = self.make_member('two@example.com')
        self.vote_stay(self.organizer, self.stay_one)
        self.vote_stay(member_one, self.stay_one)
        self.vote_stay(member_two, self.stay_two)

        self.close_voting()

        self.trip.refresh_from_db()
        self.assertEqual(self.trip.final_accommodation, self.stay_one)

    def test_stay_tie_is_resolved_by_organizer_among_top_options(self):
        member = self.make_member('member@example.com')
        self.vote_stay(self.organizer, self.stay_one)
        self.vote_stay(member, self.stay_two)
        self.close_voting()

        self.trip.refresh_from_db()
        self.assertIsNone(self.trip.final_accommodation)
        response = self.client.get(
            reverse('web:decision', args=[self.trip.slug, 'stay']),
        )
        self.assertTrue(response.context['can_choose_accommodation'])
        self.assertEqual(
            {stay.pk for stay in response.context['accommodation_leaders']},
            {self.stay_one.pk, self.stay_two.pk},
        )

        response = self.client.post(
            reverse('web:choose_accommodation', args=[self.trip.slug]),
            {'accommodation': self.stay_two.pk},
        )

        self.assertRedirects(
            response,
            reverse('web:decision', args=[self.trip.slug, 'stay']),
            fetch_redirect_response=False,
        )
        self.trip.refresh_from_db()
        self.assertEqual(self.trip.final_accommodation, self.stay_two)

    def test_no_stay_votes_leave_choice_to_organizer(self):
        self.close_voting()

        self.trip.refresh_from_db()
        self.assertIsNone(self.trip.final_accommodation)
        response = self.client.get(
            reverse('web:decision', args=[self.trip.slug, 'stay']),
        )
        self.assertTrue(response.context['can_choose_accommodation'])
        self.assertEqual(len(response.context['accommodation_leaders']), 2)
        self.assertEqual(
            response.content.decode().count('Choose final stay'),
            2,
        )
        self.assertNotContains(response, 'Choose the final stay')

    def test_organizer_menu_links_to_final_stay_and_transfer_choices(self):
        decisions_url = reverse('web:decisions', args=[self.trip.slug])
        response = self.client.get(decisions_url)
        self.assertNotContains(response, 'Choose final accommodation')
        self.assertNotContains(response, 'Choose final transfers')

        self.close_voting()
        response = self.client.get(decisions_url)

        self.assertContains(response, reverse(
            'web:decision',
            args=[self.trip.slug, 'stay'],
        ))
        self.assertContains(response, 'Choose final accommodation')
        self.assertContains(response, reverse(
            'web:decision',
            args=[self.trip.slug, 'transfers'],
        ))
        self.assertContains(response, 'Choose final transfers')

        member = self.make_member('member@example.com')
        self.client.force_login(member)
        member_response = self.client.get(decisions_url)
        self.assertNotContains(member_response, 'Organizer only')
        self.assertNotContains(member_response, 'Choose final accommodation')
        self.assertNotContains(member_response, 'Choose final transfers')

    def test_organizer_can_select_multiple_approved_final_destination_transfers(self):
        transfer_url = reverse('web:set_final_transfers', args=[self.trip.slug])
        response = self.client.post(
            transfer_url,
            {'transfers': [self.transfer_one.pk]},
        )
        self.assertRedirects(
            response,
            reverse('web:decision', args=[self.trip.slug, 'transfers']),
            fetch_redirect_response=False,
        )
        self.assertFalse(self.trip.final_transfers.exists())

        self.close_voting()
        selection_response = self.client.get(
            reverse('web:decision', args=[self.trip.slug, 'transfers']),
        )
        for transfer in (self.transfer_one, self.transfer_two):
            self.assertContains(
                selection_response,
                f'name="transfers" value="{transfer.pk}"',
            )
        self.assertContains(selection_response, 'Save final transfers')

        response = self.client.post(
            transfer_url,
            {'transfers': [self.transfer_one.pk, self.transfer_two.pk]},
        )
        self.assertRedirects(
            response,
            reverse('web:decision', args=[self.trip.slug, 'transfers']),
            fetch_redirect_response=False,
        )
        self.trip.refresh_from_db()
        self.assertSetEqual(
            set(self.trip.final_transfers.values_list('pk', flat=True)),
            {self.transfer_one.pk, self.transfer_two.pk},
        )

        self.client.post(
            transfer_url,
            {'transfers': [self.other_transfer.pk]},
        )
        self.trip.refresh_from_db()
        self.assertSetEqual(
            set(self.trip.final_transfers.values_list('pk', flat=True)),
            {self.transfer_one.pk, self.transfer_two.pk},
        )

    def test_member_cannot_choose_final_transfers(self):
        member = self.make_member('member@example.com')
        self.client.force_login(member)

        response = self.client.post(
            reverse('web:set_final_transfers', args=[self.trip.slug]),
            {'transfers': [self.transfer_one.pk]},
        )

        self.assertEqual(response.status_code, 404)
        self.assertFalse(self.trip.final_transfers.exists())


class FinalLogisticsItineraryTests(TestCase):
    def test_final_logistics_appear_in_itinerary_and_read_only_share_without_prices(self):
        user = get_user_model().objects.create_user(
            username='organizer@example.com',
            email='organizer@example.com',
            password='a-long-secret-1',
        )
        self.client.force_login(user)
        departure = date(2027, 4, 12)
        trip = Trip.objects.create(
            name='Lisbon trip',
            organizer=user,
            departure_date=departure,
            return_date=departure + timedelta(days=2),
            budget_per_person=Decimal('500.00'),
            currency='EUR',
        )
        destination = Destination.objects.create(
            trip=trip,
            city='Lisbon',
            country='Portugal',
            created_by=user,
            status=ProposalStatus.APPROVED,
        )
        trip.final_destination = destination
        trip.save(update_fields=['final_destination'])
        stay = AccommodationProposal.objects.create(
            trip=trip,
            destination=destination,
            proposed_by=user,
            name='Casa Azul',
            address='Rua Nova, 10',
            description='Private booking note.',
            estimated_cost=Decimal('987.65'),
            status=ProposalStatus.APPROVED,
        )
        transfer = TransferProposal.objects.create(
            trip=trip,
            destination=destination,
            proposed_by=user,
            name='Airport van',
            route='Airport to Casa Azul',
            description='Private transfer note.',
            estimated_cost=Decimal('54.32'),
            status=ProposalStatus.APPROVED,
        )
        trip.final_accommodation = stay
        trip.save(update_fields=['final_accommodation'])
        trip.final_transfers.set([transfer])
        itinerary = Itinerary.objects.create(
            destination=destination,
            approved_at=timezone.now(),
            approved_by=user,
        )
        activity = ActivityProposal.objects.create(
            destination=destination,
            proposed_by=user,
            name='Alfama walk',
            estimated_cost=Decimal('20.00'),
            duration_minutes=60,
            start_at=timezone.make_aware(datetime(2027, 4, 12, 10, 0)),
            status=ProposalStatus.APPROVED,
        )
        ItineraryItem.objects.create(
            itinerary=itinerary,
            activity=activity,
            start_at=activity.start_at,
            duration_minutes=activity.duration_minutes,
        )

        itinerary_response = self.client.get(
            reverse('web:itinerary', args=[trip.slug]),
        )
        self.assertContains(itinerary_response, 'Casa Azul')
        self.assertContains(itinerary_response, 'Airport van')
        self.assertContains(itinerary_response, 'Alfama walk')
        self.assertContains(itinerary_response, '987.65 EUR')
        self.assertEqual(
            len(itinerary_response.context['itinerary']['entries']),
            1,
        )

        token = create_share_token(trip, user)
        shared_response = self.client.get(
            reverse('web:share_view', args=[token]),
        )
        self.assertContains(shared_response, 'Casa Azul')
        self.assertContains(shared_response, 'Airport van')
        self.assertContains(shared_response, 'Airport to Casa Azul')
        self.assertNotContains(shared_response, 'Private booking note.')
        self.assertNotContains(shared_response, 'Private transfer note.')
        self.assertNotContains(shared_response, '987.65')
        self.assertNotContains(shared_response, '54.32')
        self.assertEqual(len(shared_response.context['shared']['days']), 1)
