"""Joining (SCRUM-11), leaving (SCRUM-12) and removing members (SCRUM-13)."""

from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from trips.models import (
    AccommodationProposal,
    AccommodationVote,
    ActivityProposal,
    ActivityScore,
    Destination,
    DestinationVote,
    Expense,
    ExpenseShare,
    ProposalStatus,
    TransferProposal,
    TransferVote,
    Trip,
    TripParticipant,
)
from web.db_context import balances_context, create_invitation


class MemberTestCase(TestCase):
    """A trip with an organizer (Ana) and one participant (Dan)."""

    def setUp(self):
        User = get_user_model()
        self.organizer = User.objects.create_user(
            username='ana@example.com', email='ana@example.com',
            password='a-long-secret-1', first_name='Ana',
        )
        self.member = User.objects.create_user(
            username='dan@example.com', email='dan@example.com',
            password='a-long-secret-2', first_name='Dan',
        )
        departure = timezone.localdate() + timedelta(days=10)
        self.trip = Trip.objects.create(
            name='Munte',
            organizer=self.organizer,
            departure_date=departure,
            return_date=departure + timedelta(days=3),
            budget_per_person=Decimal('300.00'),
            currency='RON',
        )
        TripParticipant.objects.create(trip=self.trip, user=self.member)

    def is_member(self, user):
        return self.trip.participants.filter(pk=user.pk).exists()

    def add_votes(self, user):
        """One vote of every kind by `user`, on approved proposals."""
        destination = Destination.objects.create(
            trip=self.trip, city='Brasov', country='Romania',
            created_by=self.organizer, status=ProposalStatus.APPROVED,
        )
        activity = ActivityProposal.objects.create(
            destination=destination, proposed_by=self.organizer, name='Hike',
            estimated_cost=Decimal('0.00'), duration_minutes=120,
            start_at=timezone.now(), status=ProposalStatus.APPROVED,
        )
        stay = AccommodationProposal.objects.create(
            trip=self.trip,
            destination=destination,
            proposed_by=self.organizer,
            name='Cabin',
            estimated_cost=Decimal('400.00'), status=ProposalStatus.APPROVED,
        )
        transfer = TransferProposal.objects.create(
            trip=self.trip,
            destination=destination,
            proposed_by=self.organizer,
            name='Train',
            estimated_cost=Decimal('50.00'), status=ProposalStatus.APPROVED,
        )
        DestinationVote.objects.create(destination=destination, user=user, value=True)
        ActivityScore.objects.create(activity=activity, user=user, score=5)
        AccommodationVote.objects.create(
            trip=self.trip, destination=destination, accommodation=stay, user=user,
        )
        TransferVote.objects.create(
            trip=self.trip, destination=destination, transfer=transfer, user=user,
        )
        return activity

    def votes_by(self, user):
        return (
            DestinationVote.objects.filter(user=user).count()
            + ActivityScore.objects.filter(user=user).count()
            + AccommodationVote.objects.filter(user=user).count()
            + TransferVote.objects.filter(user=user).count()
        )


class JoinTests(MemberTestCase):
    """SCRUM-11: joining a group through the invite link."""

    def setUp(self):
        super().setUp()
        self.newcomer = get_user_model().objects.create_user(
            username='ioana@example.com', email='ioana@example.com',
            password='a-long-secret-3', first_name='Ioana',
        )
        self.token = create_invitation(self.trip, self.organizer)
        self.url = reverse('web:join', args=[self.token])

    def test_signed_in_user_sees_an_accept_button_not_an_account_form(self):
        self.client.force_login(self.newcomer)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Join Munte')
        self.assertContains(response, 'Joining as')
        self.assertNotContains(response, 'name="password"')

    def test_accepting_makes_you_a_participant_and_lists_the_trip(self):
        self.client.force_login(self.newcomer)
        response = self.client.post(self.url)
        self.assertRedirects(
            response, reverse('web:join_welcome', args=[self.token]),
            fetch_redirect_response=False,
        )
        self.assertTrue(self.is_member(self.newcomer))
        self.assertContains(self.client.get(reverse('web:trips')), 'Munte')

    def test_signing_in_on_the_invite_page_joins_the_trip(self):
        response = self.client.post(
            reverse('web:join_signin', args=[self.token]),
            {'email': 'ioana@example.com', 'password': 'a-long-secret-3'},
        )
        self.assertRedirects(
            response, reverse('web:join_welcome', args=[self.token]),
            fetch_redirect_response=False,
        )
        self.assertTrue(self.is_member(self.newcomer))

    def test_a_member_is_never_added_twice(self):
        self.client.force_login(self.member)
        response = self.client.get(self.url)
        self.assertRedirects(
            response, reverse('web:trip_overview', args=[self.trip.slug]),
            fetch_redirect_response=False,
        )
        self.client.post(self.url)
        self.assertEqual(
            TripParticipant.objects.filter(trip=self.trip, user=self.member).count(), 1,
        )

    def test_invalid_or_revoked_link_shows_the_expired_page(self):
        self.client.force_login(self.newcomer)
        expired = reverse('web:join_expired')
        response = self.client.get(reverse('web:join', args=['not-a-real-token']))
        self.assertRedirects(response, expired, fetch_redirect_response=False)

        self.trip.invitations.update(revoked_at=timezone.now())
        self.assertRedirects(self.client.post(self.url), expired, fetch_redirect_response=False)
        self.assertFalse(self.is_member(self.newcomer))


class LeaveTests(MemberTestCase):
    """SCRUM-12: a participant leaves a group."""

    def setUp(self):
        super().setUp()
        self.url = reverse('web:leave_trip', args=[self.trip.slug])

    def test_confirm_page_then_leave(self):
        self.client.force_login(self.member)
        self.assertContains(self.client.get(self.url), 'Leave Munte?')
        response = self.client.post(self.url)
        self.assertRedirects(response, reverse('web:trips'), fetch_redirect_response=False)
        self.assertFalse(self.is_member(self.member))

    def test_after_leaving_the_trip_is_gone(self):
        self.client.force_login(self.member)
        self.client.post(self.url)
        self.assertNotContains(
            self.client.get(reverse('web:trips')),
            reverse('web:trip_overview', args=[self.trip.slug]),
        )
        for name in ('trip_overview', 'decisions', 'money', 'itinerary', 'balances'):
            response = self.client.get(reverse(f'web:{name}', args=[self.trip.slug]))
            self.assertEqual(response.status_code, 404, name)

    def test_my_votes_stop_counting(self):
        activity = self.add_votes(self.member)
        ActivityScore.objects.create(activity=activity, user=self.organizer, score=1)
        self.client.force_login(self.member)
        self.client.post(self.url)

        self.assertEqual(self.votes_by(self.member), 0)
        # The organizer's own score is untouched and is now the only one.
        self.assertEqual(list(activity.scores.values_list('score', flat=True)), [1])

    def test_organizer_cannot_leave(self):
        self.client.force_login(self.organizer)
        response = self.client.post(self.url)
        self.assertRedirects(
            response, reverse('web:trip_overview', args=[self.trip.slug]),
            fetch_redirect_response=False,
        )
        self.assertTrue(self.is_member(self.organizer))

    def test_overview_offers_leave_only_to_participants(self):
        overview = reverse('web:trip_overview', args=[self.trip.slug])
        self.client.force_login(self.member)
        self.assertContains(self.client.get(overview), 'Leave group')
        self.client.force_login(self.organizer)
        self.assertNotContains(self.client.get(overview), 'Leave group')

    def test_expenses_still_add_up_after_someone_leaves(self):
        expense = Expense.objects.create(
            trip=self.trip, paid_by=self.member, description='Fuel',
            amount=Decimal('100.00'), currency='RON', occurred_at=timezone.now(),
        )
        ExpenseShare.objects.create(
            expense=expense, user=self.organizer, amount_owed=Decimal('50.00'),
        )
        self.client.force_login(self.member)
        self.client.post(self.url)

        # Dan paid but is no longer a participant: the page must not break,
        # and he still shows up as owed money.
        self.client.force_login(self.organizer)
        response = self.client.get(reverse('web:balances', args=[self.trip.slug]))
        self.assertEqual(response.status_code, 200)
        names = {row['name']: row['direction'] for row in balances_context(self.trip)}
        self.assertEqual(names['Dan'], 'gets back')


class RemoveMemberTests(MemberTestCase):
    """SCRUM-13: the organizer removes a member."""

    def url(self, user):
        return reverse('web:remove_member', args=[self.trip.slug, user.pk])

    def test_organizer_removes_a_member(self):
        self.client.force_login(self.organizer)
        self.assertContains(self.client.get(self.url(self.member)), 'Remove Dan?')
        response = self.client.post(self.url(self.member))
        self.assertRedirects(
            response, reverse('web:trip_overview', args=[self.trip.slug]),
            fetch_redirect_response=False,
        )
        self.assertFalse(self.is_member(self.member))

    def test_removed_member_loses_access_and_votes(self):
        self.add_votes(self.member)
        self.client.force_login(self.organizer)
        self.client.post(self.url(self.member))
        self.assertEqual(self.votes_by(self.member), 0)

        self.client.force_login(self.member)
        response = self.client.get(reverse('web:trip_overview', args=[self.trip.slug]))
        self.assertEqual(response.status_code, 404)

    def test_only_the_organizer_can_remove(self):
        third = get_user_model().objects.create_user(
            username='ioana@example.com', email='ioana@example.com',
            password='a-long-secret-3',
        )
        TripParticipant.objects.create(trip=self.trip, user=third)
        self.client.force_login(self.member)
        response = self.client.post(self.url(third))
        self.assertEqual(response.status_code, 404)
        self.assertTrue(self.is_member(third))

    def test_organizer_cannot_remove_themself(self):
        self.client.force_login(self.organizer)
        self.client.post(self.url(self.organizer))
        self.assertTrue(self.is_member(self.organizer))

    def test_someone_outside_the_trip_cannot_be_removed(self):
        outsider = get_user_model().objects.create_user(
            username='x@example.com', email='x@example.com', password='a-long-secret-4',
        )
        self.client.force_login(self.organizer)
        self.assertEqual(self.client.post(self.url(outsider)).status_code, 404)

    def test_overview_shows_remove_only_to_the_organizer(self):
        overview = reverse('web:trip_overview', args=[self.trip.slug])
        self.client.force_login(self.organizer)
        self.assertContains(self.client.get(overview), self.url(self.member))
        third = get_user_model().objects.create_user(
            username='ioana@example.com', email='ioana@example.com',
            password='a-long-secret-3',
        )
        TripParticipant.objects.create(trip=self.trip, user=third)
        self.client.force_login(self.member)
        self.assertNotContains(self.client.get(overview), self.url(third))
