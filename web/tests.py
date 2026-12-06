from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core import mail
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from trips.models import (
    ActivityScore,
    ActivityProposal,
    Destination,
    DestinationVote,
    ProposalStatus,
    Trip,
    TripInvitation,
    TripParticipant,
)


class AuthTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username='ana@example.com',
            email='ana@example.com',
            password='a-long-secret-1',
            first_name='Ana',
        )

    def test_pages_need_login(self):
        response = self.client.get(reverse('web:trips'))
        self.assertRedirects(
            response, reverse('web:login') + '?next=/', fetch_redirect_response=False,
        )

    def test_login_and_register_pages_are_public(self):
        self.assertEqual(self.client.get(reverse('web:login')).status_code, 200)
        self.assertEqual(self.client.get(reverse('web:register')).status_code, 200)

    def test_register_creates_user_and_signs_in(self):
        response = self.client.post(reverse('web:register'), {
            'name': 'Mara Pop',
            'email': 'Mara@Example.com',
            'password': 'a-long-secret-2',
        })
        self.assertRedirects(response, reverse('web:trips'), fetch_redirect_response=False)
        user = get_user_model().objects.get(email='mara@example.com')
        self.assertEqual((user.first_name, user.last_name), ('Mara', 'Pop'))
        self.assertEqual(int(self.client.session['_auth_user_id']), user.pk)

    def test_register_rejects_duplicate_email_and_weak_password(self):
        response = self.client.post(reverse('web:register'), {
            'name': 'Ana', 'email': 'ANA@example.com', 'password': '123',
        })
        self.assertEqual(response.status_code, 200)
        self.assertIn('email', response.context['form'].errors)
        self.assertIn('password', response.context['form'].errors)

    def test_login_with_email(self):
        response = self.client.post(reverse('web:login'), {
            'email': 'ANA@example.com', 'password': 'a-long-secret-1',
        })
        self.assertRedirects(response, reverse('web:trips'), fetch_redirect_response=False)

    def test_login_follows_safe_next_only(self):
        data = {'email': 'ana@example.com', 'password': 'a-long-secret-1'}
        response = self.client.post(reverse('web:login') + '?next=/styleguide/', data)
        self.assertRedirects(response, '/styleguide/', fetch_redirect_response=False)
        self.client.logout()
        response = self.client.post(
            reverse('web:login') + '?next=https://evil.example/', data,
        )
        self.assertRedirects(response, reverse('web:trips'), fetch_redirect_response=False)

    def test_wrong_password_shows_error(self):
        response = self.client.post(reverse('web:login'), {
            'email': 'ana@example.com', 'password': 'nope',
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'don’t match an account')

    def test_logout_requires_post(self):
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(reverse('web:logout')).status_code, 405)
        response = self.client.post(reverse('web:logout'))
        self.assertRedirects(response, reverse('web:login'), fetch_redirect_response=False)
        self.assertNotIn('_auth_user_id', self.client.session)


class NewTripTests(TestCase):
    """Creating a trip (SCRUM-7) and setting its dates and budget (SCRUM-8, SCRUM-9)."""

    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username='ana@example.com', email='ana@example.com',
            password='a-long-secret-1', first_name='Ana',
        )
        self.client.force_login(self.user)
        today = timezone.localdate()
        self.start = today + timedelta(days=10)
        self.end = today + timedelta(days=13)

    def step_url(self, step):
        return reverse('web:new_trip_step', args=[step])

    def post_basics(self, name='Weekend la munte', description='', city='', country=''):
        return self.client.post(self.step_url('basics'), {
            'name': name, 'description': description, 'city': city, 'country': country,
        })

    def post_dates(self, start=None, end=None):
        return self.client.post(self.step_url('when'), {
            'start': (start or self.start).isoformat(),
            'end': (end or self.end).isoformat(),
        })

    def post_budget(self, budget='2000', currency='RON', group_size='4'):
        return self.client.post(self.step_url('budget'), {
            'budget': budget, 'currency': currency, 'group_size': group_size,
        })

    def create_trip(self, **basics):
        self.post_basics(**basics)
        self.post_dates()
        self.post_budget()
        return Trip.objects.latest('created_at')

    def test_first_step_renders_without_any_trip_in_the_database(self):
        self.assertFalse(Trip.objects.exists())
        self.assertEqual(self.client.get(reverse('web:new_trip')).status_code, 200)

    def test_every_step_renders(self):
        self.post_basics()
        self.post_dates()
        for step in ('basics', 'when', 'budget'):
            self.assertEqual(self.client.get(self.step_url(step)).status_code, 200)

    def test_name_is_required(self):
        response = self.post_basics(name='   ')
        self.assertEqual(response.status_code, 200)
        self.assertIn('name', response.context['form'].errors)
        self.assertFalse(Trip.objects.exists())

    def test_full_flow_creates_trip_with_creator_as_organizer(self):
        self.assertRedirects(self.post_basics(description='Doar noi patru'),
                             self.step_url('when'), fetch_redirect_response=False)
        self.assertRedirects(self.post_dates(), self.step_url('budget'),
                             fetch_redirect_response=False)
        response = self.post_budget()

        trip = Trip.objects.get()
        # The trip exists as soon as the budget is in; then come the invites.
        self.assertRedirects(response, self.step_url('invite'))
        self.assertEqual(trip.name, 'Weekend la munte')
        self.assertEqual(trip.description, 'Doar noi patru')
        self.assertEqual(trip.organizer, self.user)
        self.assertTrue(TripParticipant.objects.filter(trip=trip, user=self.user).exists())
        self.assertEqual((trip.departure_date, trip.return_date), (self.start, self.end))
        self.assertEqual(trip.currency, 'RON')
        self.assertEqual(trip.budget_per_person, Decimal('500.00'))
        self.assertNotIn('new_trip_draft', self.client.session)
        self.assertIsNone(trip.final_destination)

        response = self.client.post(self.step_url('invite'), {'action': 'done'})
        self.assertRedirects(response, reverse('web:trip_overview', args=[trip.slug]))

    def test_description_is_optional(self):
        self.post_basics(description='')
        self.post_dates()
        self.post_budget()
        self.assertEqual(Trip.objects.get().description, '')

    def test_new_trip_shows_in_my_list_only(self):
        self.post_basics(name='Grupul meu')
        self.post_dates()
        self.post_budget()
        self.assertContains(self.client.get(reverse('web:trips')), 'Grupul meu')

        other = get_user_model().objects.create_user(
            username='dan@example.com', email='dan@example.com', password='a-long-secret-3',
        )
        self.client.force_login(other)
        response = self.client.get(reverse('web:trips'))
        self.assertNotContains(response, 'Grupul meu')
        self.assertContains(response, 'No trips yet')

    def test_return_before_departure_is_rejected(self):
        self.post_basics()
        response = self.post_dates(start=self.end, end=self.start)
        self.assertEqual(response.status_code, 200)
        self.assertIn('end', response.context['form'].errors)

    def test_start_in_the_past_is_rejected(self):
        self.post_basics()
        yesterday = timezone.localdate() - timedelta(days=1)
        response = self.post_dates(start=yesterday, end=self.end)
        self.assertIn('start', response.context['form'].errors)

    def test_one_day_trip_is_allowed(self):
        self.post_basics()
        response = self.post_dates(start=self.start, end=self.start)
        self.assertRedirects(response, self.step_url('budget'), fetch_redirect_response=False)

    def test_budget_must_be_a_positive_number(self):
        self.post_basics()
        self.post_dates()
        for bad in ('0', '-5', 'abc', '12.345'):
            response = self.post_budget(budget=bad)
            self.assertIn('budget', response.context['form'].errors, bad)
        response = self.post_budget(group_size='0')
        self.assertIn('group_size', response.context['form'].errors)
        response = self.post_budget(currency='XYZ')
        self.assertIn('currency', response.context['form'].errors)
        self.assertFalse(Trip.objects.exists())

    def test_budget_accepts_romanian_decimal_comma(self):
        self.post_basics()
        self.post_dates()
        self.post_budget(budget='1 500,50', currency='EUR', group_size='3')
        trip = Trip.objects.get()
        self.assertEqual(trip.budget_per_person, Decimal('500.17'))
        self.assertEqual(trip.currency, 'EUR')

    def test_cannot_skip_ahead(self):
        response = self.client.get(self.step_url('budget'))
        self.assertRedirects(response, self.step_url('basics'), fetch_redirect_response=False)
        self.post_basics()
        response = self.post_budget()
        self.assertRedirects(response, self.step_url('when'), fetch_redirect_response=False)
        self.assertFalse(Trip.objects.exists())

    def test_answers_are_kept_when_going_back(self):
        self.post_basics(name='Revin la nume')
        response = self.client.get(self.step_url('basics'))
        self.assertContains(response, 'value="Revin la nume"')

    def test_same_name_gets_a_unique_slug(self):
        for _ in range(2):
            self.post_basics(name='Lisabona')
            self.post_dates()
            self.post_budget()
        self.assertEqual(
            sorted(Trip.objects.values_list('slug', flat=True)),
            ['lisabona', 'lisabona-2'],
        )

    def test_unknown_step_is_404(self):
        self.assertEqual(self.client.get(self.step_url('nope')).status_code, 404)

    def test_destination_is_optional_and_saved_when_given(self):
        trip = self.create_trip(name='Lisabona', city='Lisbon', country='Portugal')
        destination = trip.destinations.get()
        self.assertEqual((destination.city, destination.country), ('Lisbon', 'Portugal'))
        self.assertEqual(destination.trip, trip)
        self.assertEqual(destination.status, 'proposed')
        self.assertIsNone(trip.final_destination)
        self.assertEqual(Destination.objects.count(), 1)

    def test_city_without_country_is_rejected(self):
        response = self.post_basics(city='Lisbon')
        self.assertIn('country', response.context['form'].errors)

    def test_budget_step_sends_you_to_invites(self):
        self.post_basics()
        self.post_dates()
        response = self.post_budget()
        self.assertRedirects(response, self.step_url('invite'), fetch_redirect_response=False)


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
            self.trip, 'Lisbon', status=ProposalStatus.APPROVED,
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
        response = self.client.post(self.proposal_url('destination'), {
            'city': 'Porto',
            'country': 'Portugal',
            'description': 'A slower weekend by the river.',
        })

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

        response = self.client.post(self.proposal_url('activity'), {
            'destination': str(other_destination.pk),
            'name': 'Riverside walk',
            'estimated_cost': '12.50',
            'duration_minutes': '90',
            'start_at': start_at,
            'description': 'Walk along the river.',
        })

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

        response = self.client.post(self.proposal_url('activity'), {
            'destination': str(foreign_destination.pk),
            'name': 'Museum',
            'estimated_cost': '10',
            'duration_minutes': '60',
            'start_at': f'{self.departure.isoformat()}T09:30',
            'description': '',
        })

        self.assertEqual(response.status_code, 200)
        self.assertIn('destination', response.context['form'].errors)
        self.assertFalse(ActivityProposal.objects.exists())

    def test_activity_date_must_fall_within_trip_dates(self):
        outside_date = (self.return_date + timedelta(days=1)).isoformat()

        response = self.client.post(self.proposal_url('activity'), {
            'destination': str(self.final_destination.pk),
            'name': 'Museum',
            'estimated_cost': '10',
            'duration_minutes': '60',
            'start_at': f'{outside_date}T09:30',
            'description': '',
        })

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

        response = self.client.post(self.proposal_url('destination'), {
            'city': 'Porto',
            'country': 'Portugal',
            'description': '',
        })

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
        )
        self.activity = ActivityProposal.objects.create(
            destination=self.destination,
            proposed_by=self.organizer,
            name='Museum visit',
            estimated_cost=Decimal('20.00'),
            duration_minutes=90,
            start_at=timezone.now(),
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
            response = self.client.post(self.destination_url, {
                'destination': str(self.destination.pk),
                'value': value,
            })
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
        self.client.post(self.destination_url, {
            'destination': str(self.destination.pk),
            'value': 'yes',
        })
        self.client.force_login(participant)
        self.client.post(self.destination_url, {
            'destination': str(self.destination.pk),
            'value': 'no',
        })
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
            self.client.post(self.activity_url, {
                'activity': str(self.activity.pk),
                'score': score,
            })
        self.client.force_login(participant)
        self.client.post(self.activity_url, {
            'activity': str(self.activity.pk),
            'score': '5',
        })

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
        response = self.client.post(self.activity_url, {
            'activity': str(self.activity.pk),
            'score': '6',
        })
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
        response = self.client.post(self.destination_url, {
            'destination': str(self.destination.pk),
            'value': 'yes',
        })
        self.assertEqual(response.status_code, 404)
        self.assertFalse(DestinationVote.objects.exists())

    def test_closed_voting_prevents_new_or_changed_votes(self):
        self.client.post(self.destination_url, {
            'destination': str(self.destination.pk),
            'value': 'yes',
        })
        self.client.post(self.activity_url, {
            'activity': str(self.activity.pk),
            'score': '4',
        })
        self.trip.voting_closed_at = timezone.now()
        self.trip.save(update_fields=['voting_closed_at'])

        self.client.post(self.destination_url, {
            'destination': str(self.destination.pk),
            'value': 'no',
        })
        self.client.post(self.activity_url, {
            'activity': str(self.activity.pk),
            'score': '1',
        })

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


class InviteStepTests(TestCase):
    """Inviting people while creating the trip (FR-06)."""

    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username='ana@example.com', email='ana@example.com',
            password='a-long-secret-1', first_name='Ana',
        )
        self.client.force_login(self.user)
        start = timezone.localdate() + timedelta(days=10)
        url = lambda step: reverse('web:new_trip_step', args=[step])
        self.client.post(url('basics'), {'name': 'Munte'})
        self.client.post(url('when'), {
            'start': start.isoformat(),
            'end': (start + timedelta(days=2)).isoformat(),
        })
        self.client.post(url('budget'), {
            'budget': '900', 'currency': 'RON', 'group_size': '3',
        })
        self.trip = Trip.objects.get()
        self.url = url('invite')

    def invite(self, email):
        return self.client.post(self.url, {'action': 'add', 'invite': email})

    def test_group_link_is_shown_once_and_stored_as_hash(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        link = response.context['invite_link']
        self.assertIn('/join/', link)
        token = link.rstrip('/').rsplit('/', 1)[1]
        invitation = self.trip.invitations.get(email='')
        self.assertNotEqual(invitation.token_hash, token)
        self.assertNotIn(token, str(dict(self.client.session)))

        # Reloading shows no link and makes no second one.
        response = self.client.get(self.url)
        self.assertEqual(response.context['invite_link'], '')
        self.assertEqual(self.trip.invitations.filter(email='').count(), 1)

    def test_invite_by_email_creates_invitation_and_sends_mail(self):
        response = self.invite('Dan@Example.com')
        self.assertRedirects(response, self.url, fetch_redirect_response=False)
        invitation = self.trip.invitations.get(email='dan@example.com')
        self.assertEqual(invitation.created_by, self.user)
        self.assertTrue(invitation.is_active)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ['dan@example.com'])
        self.assertIn('/join/', mail.outbox[0].body)
        self.assertContains(self.client.get(self.url), 'dan@example.com')

    def test_invalid_duplicate_and_own_email_are_rejected(self):
        self.invite('dan@example.com')
        for email in ('not-an-email', 'DAN@example.com', 'ana@example.com'):
            response = self.invite(email)
            self.assertEqual(response.status_code, 200, email)
            self.assertIn('invite', response.context['form'].errors, email)
        self.assertEqual(self.trip.invitations.exclude(email='').count(), 1)

    def test_removing_an_invite_revokes_it(self):
        self.invite('dan@example.com')
        invitation = self.trip.invitations.get(email='dan@example.com')
        self.client.post(self.url, {'action': f'remove:{invitation.pk}'})
        invitation.refresh_from_db()
        self.assertFalse(invitation.is_active)
        self.assertNotContains(self.client.get(self.url), 'dan@example.com')

    def test_new_link_revokes_the_old_one(self):
        self.client.get(self.url)
        old = self.trip.invitations.get(email='')
        response = self.client.post(self.url, {'action': 'new_link'})
        self.assertEqual(response.status_code, 200)
        self.assertIn('/join/', response.context['invite_link'])
        self.assertFalse(response.context['form'].errors)
        old.refresh_from_db()
        self.assertFalse(old.is_active)
        self.assertEqual(
            self.trip.invitations.filter(email='', revoked_at__isnull=True).count(), 1,
        )

    def test_invited_person_joins_the_right_trip(self):
        self.invite('dan@example.com')
        link = mail.outbox[0].body.split('Join the group here: ')[1].split()[0]
        self.client.logout()

        response = self.client.get(link)
        self.assertContains(response, 'Join Munte')
        response = self.client.post(link, {
            'name': 'Dan Pop', 'email': 'dan@example.com', 'password': 'a-long-secret-2',
        })
        dan = get_user_model().objects.get(email='dan@example.com')
        self.assertTrue(TripParticipant.objects.filter(trip=self.trip, user=dan).exists())

        # Back on the invite page, Dan shows as joined, not as still invited.
        self.client.force_login(self.user)
        session = self.client.session
        session['new_trip_created'] = {'slug': self.trip.slug, 'draft': {}}
        session.save()
        response = self.client.get(self.url)
        self.assertEqual(response.context['members'], [dan])
        self.assertEqual(response.context['invited'], [])

    def test_revoked_link_goes_to_expired_page(self):
        self.invite('dan@example.com')
        link = mail.outbox[0].body.split('Join the group here: ')[1].split()[0]
        self.client.post(self.url, {
            'action': f'remove:{self.trip.invitations.get(email="dan@example.com").pk}',
        })
        self.client.logout()
        self.assertRedirects(self.client.get(link), reverse('web:join_expired'),
                             fetch_redirect_response=False)

    def test_only_the_creator_reaches_the_invite_step(self):
        other = get_user_model().objects.create_user(
            username='dan@example.com', email='dan@example.com', password='a-long-secret-3',
        )
        self.client.force_login(other)
        self.assertRedirects(self.client.get(self.url), reverse('web:new_trip'),
                             fetch_redirect_response=False)

    def test_overview_shows_budget_per_person(self):
        response = self.client.get(reverse('web:trip_overview', args=[self.trip.slug]))
        self.assertContains(response, '300 RON / person')
