"""The itinerary window: generating, reading and approving the itinerary."""

from datetime import date, datetime, timedelta, timezone as dt_timezone
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from planner.models import ItineraryPlan
from trips.models import (
    ActivityProposal,
    ActivityScore,
    Destination,
    Itinerary,
    ItineraryItem,
    ProposalStatus,
    Trip,
    TripParticipant,
)


def user(email):
    return get_user_model().objects.create_user(
        username=email, email=email, password='a-long-secret-1',
    )


class WindowTests(TestCase):
    def setUp(self):
        self.organizer = user('ana@example.com')
        self.friend = user('dan@example.com')
        self.trip = Trip.objects.create(
            name='Lisbon',
            organizer=self.organizer,
            departure_date=date(2027, 6, 19),
            return_date=date(2027, 6, 21),
            budget_per_person=Decimal('100.00'),   # 200 EUR for the two of them
            currency='EUR',
            voting_closed_at=timezone.now(),
        )
        TripParticipant.objects.create(trip=self.trip, user=self.friend)
        self.destination = Destination.objects.create(
            trip=self.trip,
            city='Lisbon',
            country='Portugal',
            created_by=self.organizer,
            status=ProposalStatus.APPROVED,
        )
        self.trip.final_destination = self.destination
        self.trip.save()
        self.url = reverse('planner:itinerary', args=[self.trip.slug])
        self.client.force_login(self.organizer)

    def activity(self, name, day, hour, minutes, cost, scores=(), *,
                 status=ProposalStatus.APPROVED, rejection_reason=''):
        activity = ActivityProposal.objects.create(
            destination=self.destination,
            proposed_by=self.organizer,
            name=name,
            estimated_cost=Decimal(cost),
            duration_minutes=minutes,
            start_at=datetime(2027, 6, day, hour, tzinfo=dt_timezone.utc),
            status=status,
            rejection_reason=rejection_reason,
        )
        for member, score in zip([self.organizer, self.friend], scores):
            ActivityScore.objects.create(activity=activity, user=member, score=score)
        return activity

    def generate(self, follow=True, **data):
        return self.client.post(
            self.url,
            {'action': 'generate', 'day_hours': '8', 'daily_budget': '', **data},
            follow=follow,
        )

    def itinerary(self):
        return Itinerary.objects.get(destination=self.destination)

    def chosen(self):
        return [item.activity.name for item in self.itinerary().items.all()]

    # ---- Generating -----------------------------------------------------------

    def test_generating_saves_the_itinerary_with_the_reasons(self):
        self.activity('Tram 28', 19, 10, 120, '50', [5, 5])
        self.activity('Fado night', 19, 11, 60, '20', [3, 3])
        self.activity('Belém', 20, 10, 60, '30', [4, 4])

        response = self.generate()

        self.assertRedirects(response, self.url)
        self.assertEqual(self.chosen(), ['Tram 28', 'Belém'])
        reasons = list(self.itinerary().items.values_list('reason', flat=True))
        self.assertEqual(
            reasons[0], 'Group score 5.0 from 2 votes, and it fits the day and the budget.',
        )
        plan = ItineraryPlan.objects.get(trip=self.trip)
        self.assertEqual(plan.generated_by, self.organizer)
        self.assertEqual([entry['name'] for entry in plan.excluded], ['Fado night'])
        self.assertContains(response, 'The itinerary is generated: 2 activities.')
        self.assertContains(response, 'Saturday, June 19')
        self.assertContains(response, 'Left out')
        self.assertContains(
            response,
            'Overlaps “Tram 28” (10:00–12:00), which is in the plan with a group '
            'score of 5.0 (this one: 3.0).',
        )
        self.assertContains(response, '80 EUR of 200 EUR')

    def test_main_itinerary_page_shows_the_generated_itinerary(self):
        self.activity('Tram 28', 19, 10, 120, '50', [5, 5])
        self.generate()

        response = self.client.get(reverse('web:itinerary', args=[self.trip.slug]))

        self.assertContains(response, 'Tram 28')
        # "Final destination selected" leads to the map of the day.
        self.assertEqual(
            response.context['itinerary']['nudge']['url'],
            reverse('web:itinerary_map', args=[self.trip.slug]),
        )

    def test_activities_that_cannot_be_chosen_say_why(self):
        self.activity('Tram 28', 19, 10, 60, '10', [5, 5])
        self.activity('Seafood dinner', 19, 19, 60, '10', [4, 4],
                      status=ProposalStatus.REJECTED,
                      rejection_reason='We eat at the market instead')
        self.activity('Surf lesson', 20, 9, 60, '10', status=ProposalStatus.PROPOSED)
        self.activity('Sintra', 20, 12, 60, '10')
        self.activity('Day after', 21, 9, 60, '10', [5, 5])
        self.activity('Old idea', 20, 15, 60, '10', [5, 5], status=ProposalStatus.REMOVED)
        # A day after the return date, so outside the trip.
        ActivityProposal.objects.filter(name='Day after').update(
            start_at=datetime(2027, 6, 22, 9, tzinfo=dt_timezone.utc),
        )

        response = self.generate()

        self.assertEqual(self.chosen(), ['Tram 28'])
        # Rejected activities are left out of the build entirely, like deleted ones.
        self.assertNotContains(response, 'Seafood dinner')
        self.assertNotContains(response, 'We eat at the market instead')
        self.assertContains(response, 'Awaiting the organizer’s review, so it could not be scored yet.')
        self.assertContains(response, 'Nobody has scored it yet, so it cannot be weighed.')
        self.assertContains(response, 'Falls outside the trip dates.')
        self.assertNotContains(response, 'Old idea')

    def test_the_hours_in_a_day_are_respected(self):
        self.activity('Tram 28', 19, 9, 180, '10', [5, 5])
        self.activity('Belém', 19, 14, 180, '10', [4, 4])

        response = self.generate(day_hours='4')

        self.assertEqual(self.chosen(), ['Tram 28'])
        self.assertContains(
            response,
            'Sat Jun 19 is full: it would bring the day to 6 h of plans, over the 4 h limit.',
        )

    def test_the_daily_cap_is_respected_and_saved(self):
        self.activity('Tram 28', 19, 9, 60, '40', [5, 5])
        self.activity('Belém', 19, 14, 60, '40', [4, 4])

        response = self.generate(daily_budget='50')

        self.assertEqual(self.chosen(), ['Tram 28'])
        self.assertEqual(ItineraryPlan.objects.get().daily_budget, Decimal('50'))
        self.assertContains(response, 'over the daily cap of 50 EUR')

    def test_a_pinned_activity_goes_in_whatever_it_scored(self):
        self.activity('Tram 28', 19, 10, 120, '10', [5, 5])
        pinned = self.activity('Fado night', 19, 11, 60, '10', [2, 2])

        self.generate(pinned=[str(pinned.pk)])

        self.assertEqual(self.chosen(), ['Fado night'])
        self.assertTrue(self.itinerary().items.get().reason.startswith('Pinned by the organizer.'))

    def test_overlapping_pins_are_refused_with_the_reason(self):
        a = self.activity('Tram 28', 19, 10, 120, '10', [5, 5])
        b = self.activity('Fado night', 19, 11, 60, '10', [2, 2])

        response = self.generate(pinned=[str(a.pk), str(b.pk)])

        self.assertContains(response, '“Tram 28” and “Fado night” are both pinned')
        self.assertFalse(Itinerary.objects.exists())
        # The settings stay saved so the organizer can see what to change.
        self.assertEqual(ItineraryPlan.objects.get().pinned.count(), 2)

    def test_when_nothing_fits_nothing_is_saved(self):
        self.activity('Yacht', 19, 10, 120, '500', [5, 5])

        response = self.generate(follow=False)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Nothing fits.')
        self.assertContains(response, 'Costs 500 EUR on its own, more than the 200 EUR budget')
        self.assertFalse(Itinerary.objects.exists())

    def test_generating_again_clears_the_approval(self):
        self.activity('Tram 28', 19, 10, 120, '50', [5, 5])
        self.generate()

        response = self.client.post(self.url, {'action': 'approve'}, follow=True)
        self.assertContains(response, 'The itinerary is approved.')
        self.assertEqual(self.itinerary().approved_by, self.organizer)

        self.generate()
        self.assertIsNone(self.itinerary().approved_at)

    def test_approving_before_generating_is_refused(self):
        response = self.client.post(self.url, {'action': 'approve'}, follow=True)

        self.assertContains(response, 'Generate the itinerary before approving it.')
        self.assertFalse(Itinerary.objects.exists())

    def test_an_activity_changed_after_generating_is_flagged(self):
        activity = self.activity('Tram 28', 19, 10, 120, '50', [5, 5])
        self.generate()
        activity.status = ProposalStatus.REJECTED
        activity.save()

        response = self.client.get(self.url)

        self.assertContains(
            response,
            'Since the itinerary was generated, this activity was rejected. Generate it again.',
        )

    # ---- The form ---------------------------------------------------------------

    def test_only_votable_activities_can_be_pinned(self):
        self.activity('Tram 28', 19, 10, 60, '10', [5, 5])
        rejected = self.activity('Seafood dinner', 19, 19, 60, '10',
                                 status=ProposalStatus.REJECTED)
        pending = self.activity('Surf lesson', 20, 9, 60, '10',
                                status=ProposalStatus.PROPOSED)

        for activity in (rejected, pending):
            response = self.generate(follow=False, pinned=[str(activity.pk)])
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, 'Pin activities from the list.')
        self.assertFalse(Itinerary.objects.exists())

    def test_the_daily_cap_is_validated(self):
        self.activity('Tram 28', 19, 10, 60, '10', [5, 5])

        response = self.generate(follow=False, daily_budget='abc')
        self.assertContains(response, 'Enter the daily cap as a number, e.g. 150.')
        response = self.generate(follow=False, daily_budget='0')
        self.assertContains(response, 'The daily cap has to be more than zero.')
        response = self.generate(follow=False, daily_budget='12.345')
        self.assertContains(response, 'Use at most two decimals.')
        self.assertFalse(Itinerary.objects.exists())

        self.generate(daily_budget='1 500')
        self.assertEqual(ItineraryPlan.objects.get().daily_budget, Decimal('1500'))

    def test_the_hours_must_be_one_of_the_choices(self):
        response = self.generate(follow=False, day_hours='30')

        self.assertContains(response, 'Choose one of the listed hours.')
        self.assertFalse(ItineraryPlan.objects.exists())

    # ---- Who sees what ------------------------------------------------------

    def test_members_see_the_itinerary_but_cannot_change_it(self):
        self.activity('Tram 28', 19, 10, 120, '50', [5, 5])
        self.generate()
        self.client.force_login(self.friend)

        response = self.client.get(self.url)
        self.assertContains(response, 'Tram 28')
        self.assertContains(response, 'The organizer&rsquo;s limits')
        self.assertContains(response, 'Up to 8 h of plans a day.')
        self.assertNotContains(response, 'name="day_hours"')
        self.assertNotContains(response, 'Approve this itinerary')

        self.assertEqual(self.generate(follow=False).status_code, 404)
        self.assertEqual(
            self.client.post(self.url, {'action': 'approve'}).status_code, 404,
        )
        self.assertIsNone(self.itinerary().approved_at)

    def test_outsiders_cannot_open_the_window(self):
        self.client.force_login(user('eve@example.com'))

        self.assertEqual(self.client.get(self.url).status_code, 404)

    def test_without_a_final_destination_there_is_nothing_to_generate(self):
        self.trip.final_destination = None
        self.trip.save()

        self.assertContains(self.client.get(self.url), 'No final destination yet.')
        response = self.generate()
        self.assertContains(
            response, 'Choose the final destination before generating the itinerary.',
        )
        self.assertFalse(Itinerary.objects.exists())

    def test_the_window_says_when_voting_is_still_open(self):
        self.assertNotContains(self.client.get(self.url), 'Voting is still open.')

        self.trip.voting_closed_at = None
        self.trip.save()

        self.assertContains(self.client.get(self.url), 'Voting is still open.')

    def test_an_itinerary_made_elsewhere_is_marked(self):
        activity = self.activity('Tram 28', 19, 10, 120, '50', [5, 5])
        itinerary = Itinerary.objects.create(destination=self.destination)
        ItineraryItem.objects.create(
            itinerary=itinerary,
            activity=activity,
            start_at=activity.start_at,
            duration_minutes=activity.duration_minutes,
        )

        response = self.client.get(self.url)

        self.assertContains(response, 'Tram 28')
        self.assertContains(response, 'This itinerary was not generated here')
        self.assertContains(response, 'No reason recorded.')
