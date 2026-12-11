"""Tests for the itinerary build (FR-19 to FR-22, FR-25, R-11, NFR-04)."""

import itertools
import random
from datetime import datetime, time, timedelta
from decimal import Decimal
from fractions import Fraction

from django.contrib.auth import get_user_model
from django.contrib.messages import get_messages
from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from django.utils import timezone

from trips.itinerary_builder import (
    Candidate,
    ItineraryBuildError,
    Limits,
    build_itinerary,
    choose,
    explain,
)
from trips.models import (
    ActivityProposal,
    ActivityScore,
    ConstraintKind,
    Destination,
    Itinerary,
    ItineraryConstraint,
    ProposalStatus,
    Trip,
    TripParticipant,
)

_ids = itertools.count(1)


def cand(name, day, hour, minutes, cost, score, *, minute=0, votes=4, pinned=False):
    """A candidate on June ``day`` 2027; ``cost`` in whole units, ``score`` a mean."""
    start = datetime(2027, 6, day, hour, minute)
    return Candidate(
        id=next(_ids),
        name=name,
        start=start,
        end=start + timedelta(minutes=minutes),
        day=start.date(),
        minutes=minutes,
        cost=cost * 100,
        score=Fraction(score),
        votes=votes,
        pinned=pinned,
    )


def limits(budget, day_hours=24, day_budget=None):
    return Limits(
        budget=budget * 100,
        day_minutes=day_hours * 60,
        day_budget=day_budget * 100 if day_budget is not None else None,
        currency='EUR',
    )


def names(chosen):
    return {candidate.name for candidate in chosen}


class ChooseTests(SimpleTestCase):
    def test_picks_the_highest_total_score_within_the_budget(self):
        a = cand('A', 19, 9, 60, 300, 5)
        b = cand('B', 19, 11, 60, 200, 4)
        c = cand('C', 19, 13, 60, 200, 4)
        chosen = choose([a, b, c], limits(400))
        self.assertEqual(names(chosen), {'B', 'C'})
        reasons = explain([a, b, c], chosen, limits(400))
        self.assertIn('over the 400 EUR budget', reasons[a.id])
        self.assertIn('Group score 4.0 from 4 votes', reasons[b.id])

    def test_two_shorter_activities_beat_one_long_overlapping_one(self):
        long = cand('Long', 19, 10, 240, 0, Fraction(9, 2))
        first = cand('First', 19, 10, 120, 0, 3)
        second = cand('Second', 19, 12, 120, 0, 3)
        chosen = choose([long, first, second], limits(100))
        self.assertEqual(names(chosen), {'First', 'Second'})
        reason = explain([long, first, second], chosen, limits(100))[long.id]
        self.assertIn('Overlaps “First” and “Second”', reason)
        self.assertIn('combined group score of 6.0 (this one: 4.5)', reason)

    def test_back_to_back_activities_do_not_overlap(self):
        first = cand('First', 19, 10, 60, 0, 3)
        second = cand('Second', 19, 11, 60, 0, 3)
        self.assertEqual(len(choose([first, second], limits(100))), 2)

    def test_hours_in_a_day_are_respected(self):
        acts = [
            cand('Morning', 19, 9, 120, 0, 3),
            cand('Noon', 19, 12, 120, 0, 5),
            cand('Evening', 19, 18, 120, 0, 4),
            cand('Next day', 20, 9, 120, 0, 1),
        ]
        chosen = choose(acts, limits(100, day_hours=4))
        self.assertEqual(names(chosen), {'Noon', 'Evening', 'Next day'})
        reason = explain(acts, chosen, limits(100, day_hours=4))[acts[0].id]
        self.assertEqual(
            reason,
            'Sat Jun 19 is full: it would bring the day to 6 h of plans, over the 4 h limit.',
        )

    def test_the_daily_cap_is_respected(self):
        acts = [
            cand('Pricey', 19, 9, 60, 80, 5),
            cand('Cheap', 19, 12, 60, 30, 4),
            cand('Cheaper', 19, 15, 60, 20, 3),
        ]
        chosen = choose(acts, limits(1000, day_budget=60))
        self.assertEqual(names(chosen), {'Cheap', 'Cheaper'})
        reason = explain(acts, chosen, limits(1000, day_budget=60))[acts[0].id]
        self.assertIn('more than the daily cap of 60 EUR', reason)

    def test_a_pinned_activity_goes_in_even_with_a_lower_score(self):
        best = cand('Best', 19, 10, 120, 0, 5)
        pinned = cand('Pinned', 19, 11, 60, 0, 2, pinned=True)
        chosen = choose([best, pinned], limits(100))
        self.assertEqual(names(chosen), {'Pinned'})
        reasons = explain([best, pinned], chosen, limits(100))
        self.assertIn('which the organizer pinned', reasons[best.id])
        self.assertTrue(reasons[pinned.id].startswith('Pinned by the organizer.'))

    def test_overlapping_pins_cannot_be_built(self):
        a = cand('A', 19, 10, 120, 0, 3, pinned=True)
        b = cand('B', 19, 11, 60, 0, 3, pinned=True)
        with self.assertRaisesMessage(ItineraryBuildError, '“A” and “B” are both pinned'):
            choose([a, b], limits(100))

    def test_pins_over_the_budget_cannot_be_built(self):
        a = cand('A', 19, 10, 60, 80, 3, pinned=True)
        b = cand('B', 20, 10, 60, 80, 3, pinned=True)
        with self.assertRaisesMessage(ItineraryBuildError, 'pinned activities cost 160 EUR'):
            choose([a, b], limits(100))

    def test_ties_go_to_the_cheaper_set(self):
        dear = cand('Dear', 19, 10, 60, 50, 4)
        cheap = cand('Cheap', 19, 10, 60, 10, 4)
        self.assertEqual(names(choose([dear, cheap], limits(100))), {'Cheap'})

    def test_an_overnight_activity_cannot_overlap_the_next_morning(self):
        late = cand('Late', 19, 22, 240, 0, 5)       # until 02:00 on the 20th
        early = cand('Early', 20, 1, 60, 0, 4)
        chosen = choose([late, early], limits(100))
        self.assertEqual(names(chosen), {'Late'})

    def test_matches_an_exhaustive_search(self):
        """The result is optimal and never breaks a limit (NFR-04)."""
        rng = random.Random(20261207)
        for _ in range(300):
            acts = []
            for index in range(rng.randint(0, 9)):
                start = datetime(2027, 6, rng.choice([19, 20, 21]), rng.randint(6, 23),
                                 rng.choice([0, 30]))
                minutes = rng.choice([30, 60, 90, 120, 180, 240])
                acts.append(Candidate(
                    id=index, name=f'A{index}', start=start,
                    end=start + timedelta(minutes=minutes), day=start.date(),
                    minutes=minutes, cost=rng.randint(0, 30) * 1000,
                    score=Fraction(rng.randint(4, 20), 4), votes=4,
                    pinned=rng.random() < 0.1,
                ))
            lim = Limits(
                budget=rng.randint(0, 120) * 1000,
                day_minutes=rng.choice([60, 120, 240, 360, 600]),
                day_budget=rng.choice([None, rng.randint(0, 60) * 1000]),
                currency='EUR',
            )
            best = _brute_force(acts, lim)
            if best is None:
                with self.assertRaises(ItineraryBuildError):
                    choose(acts, lim)
                continue
            chosen = choose(acts, lim)
            self.assertTrue(_feasible(chosen, acts, lim), (acts, lim, chosen))
            self.assertEqual(
                (sum(c.score for c in chosen), sum(c.cost for c in chosen)),
                best,
                (acts, lim),
            )
            # An optimal plan has no room for anything it skipped, so every
            # activity left out gets a concrete reason.
            self.assertNotIn(
                'The plan scores higher without it.',
                explain(acts, chosen, lim).values(),
            )


def _feasible(subset, acts, lim):
    if not {a.id for a in acts if a.pinned} <= {c.id for c in subset}:
        return False
    for a, b in itertools.combinations(subset, 2):
        if a.start < b.end and b.start < a.end:
            return False
    if sum(c.cost for c in subset) > lim.budget:
        return False
    for day in {c.day for c in subset}:
        on_day = [c for c in subset if c.day == day]
        if sum(c.minutes for c in on_day) > lim.day_minutes:
            return False
        if lim.day_budget is not None and sum(c.cost for c in on_day) > lim.day_budget:
            return False
    return True


def _brute_force(acts, lim):
    """(best score, cheapest cost for it) over every subset, or None."""
    best = None
    for size in range(len(acts) + 1):
        for subset in itertools.combinations(acts, size):
            if _feasible(subset, acts, lim):
                key = (sum(c.score for c in subset), -sum(c.cost for c in subset))
                if best is None or key > best:
                    best = key
    return None if best is None else (best[0], -best[1])


class BuildTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.organizer = User.objects.create_user(
            username='ana@example.com', email='ana@example.com',
            password='a-long-secret-1', first_name='Ana',
        )
        self.friend = User.objects.create_user(
            username='bo@example.com', email='bo@example.com',
            password='a-long-secret-2', first_name='Bo',
        )
        self.departure = timezone.localdate() + timedelta(days=10)
        self.trip = Trip.objects.create(
            name='Lisabona',
            organizer=self.organizer,
            departure_date=self.departure,
            return_date=self.departure + timedelta(days=2),
            budget_per_person=Decimal('100.00'),   # 200 for the two of them
            currency='EUR',
        )
        TripParticipant.objects.create(trip=self.trip, user=self.friend)
        self.destination = Destination.objects.create(
            trip=self.trip, city='Lisbon', country='Portugal',
            created_by=self.organizer, status=ProposalStatus.APPROVED,
        )
        self.trip.final_destination = self.destination
        self.trip.save()
        self.client.force_login(self.organizer)

    def activity(self, name, hour, minutes, cost, scores, *, day=1,
                 status=ProposalStatus.APPROVED, rejection_reason=''):
        start = timezone.make_aware(
            datetime.combine(self.departure + timedelta(days=day), time(hour))
        )
        activity = ActivityProposal.objects.create(
            destination=self.destination, proposed_by=self.organizer, name=name,
            estimated_cost=Decimal(cost), duration_minutes=minutes, start_at=start,
            status=status, rejection_reason=rejection_reason,
        )
        for user, score in zip([self.organizer, self.friend], scores):
            ActivityScore.objects.create(activity=activity, user=user, score=score)
        return activity

    def test_build_saves_the_chosen_activities_and_every_reason(self):
        sail = self.activity('Sail', 18, 120, '150', [5, 5])
        walk = self.activity('Walk', 10, 120, '0', [4, 4])
        museum = self.activity('Museum', 18, 60, '20', [3, 4])
        self.activity('Unscored', 12, 60, '0', [])
        # Only approved activities can be scored, so these two have no scores.
        self.activity('Pending', 14, 60, '0', [], status=ProposalStatus.PROPOSED)
        self.activity(
            'Rejected', 16, 60, '0', [], status=ProposalStatus.REJECTED,
            rejection_reason='Closed that weekend',
        )
        self.activity('Before the trip', 10, 60, '0', [5], day=-3)
        self.activity('Deleted', 15, 60, '0', [], status=ProposalStatus.REMOVED)

        itinerary = build_itinerary(self.trip)

        items = list(itinerary.items.select_related('activity'))
        self.assertEqual([item.activity for item in items], [walk, sail])
        self.assertEqual([item.position for item in items], [0, 1])
        self.assertIn('Group score 4.0 from 2 votes', items[0].reason)
        reasons = {entry['name']: entry['reason'] for entry in itinerary.excluded}
        self.assertEqual(
            set(reasons),
            {'Museum', 'Unscored', 'Pending', 'Rejected', 'Before the trip'},
        )
        self.assertIn('Overlaps “Sail”', reasons['Museum'])
        self.assertIn('Nobody has scored it yet', reasons['Unscored'])
        self.assertIn('Awaiting the organizer’s review', reasons['Pending'])
        self.assertEqual(
            reasons['Rejected'], 'Rejected by the organizer: “Closed that weekend”',
        )
        self.assertIn('outside the trip dates', reasons['Before the trip'])
        self.assertIsNotNone(itinerary.generated_at)
        self.assertNotIn(museum.pk, [item.activity_id for item in items])

    def test_the_budget_is_the_per_person_budget_times_the_group(self):
        self.activity('Dear', 10, 60, '150', [5, 5])
        self.activity('Dearer', 12, 60, '100', [5, 5])
        itinerary = build_itinerary(self.trip)
        self.assertEqual(itinerary.items.count(), 1)
        self.assertIn('over the 200 EUR budget', itinerary.excluded[0]['reason'])

    def test_rebuilding_clears_the_approval(self):
        self.activity('Walk', 10, 60, '0', [4, 4])
        itinerary = build_itinerary(self.trip)
        itinerary.approved_at = timezone.now()
        itinerary.approved_by = self.organizer
        itinerary.save()
        itinerary = build_itinerary(self.trip)
        self.assertIsNone(itinerary.approved_at)
        self.assertEqual(itinerary.items.count(), 1)
        self.assertEqual(Itinerary.objects.count(), 1)

    def test_without_a_final_destination_there_is_nothing_to_build(self):
        self.trip.final_destination = None
        self.trip.save()
        with self.assertRaisesMessage(ItineraryBuildError, 'final destination'):
            build_itinerary(self.trip)

    # ---- Views -------------------------------------------------------------

    def constraints_url(self):
        return reverse('web:constraints', args=[self.trip.slug])

    def build_url(self):
        return reverse('web:itinerary_build', args=[self.trip.slug])

    def test_organizer_saves_constraints_and_builds(self):
        walk = self.activity('Walk', 10, 120, '0', [4, 4])
        museum = self.activity('Museum', 13, 120, '20', [2, 2])
        self.activity('Sail', 18, 120, '150', [5, 5])

        response = self.client.post(self.constraints_url(), {
            'must_have': [str(museum.pk)],
            'day_budget': '180',
            'day_hours': '4',
        })

        self.assertRedirects(response, self.build_url())
        self.trip.refresh_from_db()
        self.assertEqual(self.trip.day_hours, 4)
        cap = ItineraryConstraint.objects.get(kind=ConstraintKind.DAILY_BUDGET)
        self.assertEqual(cap.amount, Decimal('180'))
        self.assertTrue(ItineraryConstraint.objects.filter(
            kind=ConstraintKind.MUST_INCLUDE, activity=museum,
        ).exists())
        itinerary = Itinerary.objects.get(destination=self.destination)
        # Four hours a day: the pinned museum and the sail fill the day.
        self.assertEqual(
            {item.activity.name for item in itinerary.items.all()}, {'Museum', 'Sail'},
        )
        page = self.client.get(self.build_url())
        self.assertContains(page, 'Pinned by the organizer.')
        self.assertContains(page, 'is full')
        self.assertContains(page, 'Approve this itinerary')

        # Unpinning and clearing the cap removes those constraints again.
        self.client.post(self.constraints_url(), {'day_budget': '', 'day_hours': '8'})
        self.assertFalse(ItineraryConstraint.objects.exclude(kind=ConstraintKind.NOTE).exists())
        self.assertEqual(
            {item.activity for item in itinerary.items.all()},
            {walk, museum, ActivityProposal.objects.get(name='Sail')},
        )

    def test_pins_that_do_not_fit_send_the_organizer_back_with_the_reason(self):
        a = self.activity('A', 10, 120, '0', [4, 4])
        b = self.activity('B', 11, 60, '0', [4, 4])
        response = self.client.post(self.constraints_url(), {
            'must_have': [str(a.pk), str(b.pk)],
            'day_hours': '8',
        })
        self.assertRedirects(
            response, self.constraints_url(), fetch_redirect_response=False,
        )
        messages = [str(m) for m in get_messages(response.wsgi_request)]
        self.assertTrue(any('both pinned' in message for message in messages))
        self.assertFalse(Itinerary.objects.exists())

    def test_only_votable_activities_can_be_pinned(self):
        rejected = self.activity(
            'Rejected river cruise', 10, 60, '0', [], status=ProposalStatus.REJECTED,
        )
        pending = self.activity(
            'Pending tile workshop', 12, 60, '0', [], status=ProposalStatus.PROPOSED,
        )
        page = self.client.get(self.constraints_url())
        self.assertNotContains(page, 'Rejected river cruise')
        self.assertNotContains(page, 'Pending tile workshop')
        for activity in (rejected, pending):
            response = self.client.post(self.constraints_url(), {
                'must_have': [str(activity.pk)], 'day_hours': '8',
            })
            self.assertContains(response, 'Pick activities from the list.')
        self.assertFalse(ItineraryConstraint.objects.exists())

    def test_an_activity_in_the_itinerary_cannot_be_deleted(self):
        walk = self.activity('Walk', 10, 60, '0', [4, 4])
        build_itinerary(self.trip)
        url = reverse('web:proposal_delete', args=[self.trip.slug, 'activity', walk.pk])
        response = self.client.post(url)
        self.assertRedirects(
            response, reverse('web:decisions', args=[self.trip.slug]),
            fetch_redirect_response=False,
        )
        messages = [str(m) for m in get_messages(response.wsgi_request)]
        self.assertIn('This activity is in the trip’s itinerary and can’t be deleted.', messages)
        walk.refresh_from_db()
        self.assertEqual(walk.status, ProposalStatus.APPROVED)
        self.assertEqual(walk.scores.count(), 2)

    def test_the_pages_say_when_voting_is_still_open(self):
        self.activity('Walk', 10, 60, '0', [4, 4])
        build_itinerary(self.trip)
        self.assertContains(self.client.get(self.constraints_url()), 'Voting is still open.')
        self.assertContains(self.client.get(self.build_url()), 'Voting is still open')
        self.trip.voting_closed_at = timezone.now()
        self.trip.save()
        self.assertNotContains(self.client.get(self.constraints_url()), 'Voting is still open')
        self.assertNotContains(self.client.get(self.build_url()), 'Voting is still open')

    def test_a_bad_daily_cap_is_shown_on_the_form(self):
        response = self.client.post(self.constraints_url(), {
            'day_budget': 'lots', 'day_hours': '8',
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Enter the daily cap as a number')
        self.assertFalse(Itinerary.objects.exists())

    def test_only_the_organizer_can_set_constraints_or_approve(self):
        self.activity('Walk', 10, 60, '0', [4, 4])
        build_itinerary(self.trip)
        self.client.force_login(self.friend)
        self.assertEqual(self.client.get(self.constraints_url()).status_code, 404)
        self.assertEqual(self.client.post(self.build_url()).status_code, 404)
        page = self.client.get(self.build_url())
        self.assertContains(page, 'Group score 4.0 from 2 votes')
        self.assertNotContains(page, 'Approve this itinerary')

    def test_outsiders_cannot_see_the_build(self):
        outsider = get_user_model().objects.create_user(
            username='cy@example.com', email='cy@example.com', password='a-long-secret-3',
        )
        self.client.force_login(outsider)
        self.assertEqual(self.client.get(self.build_url()).status_code, 404)
        self.assertEqual(self.client.get(self.constraints_url()).status_code, 404)

    def test_organizer_approves_the_built_itinerary(self):
        self.activity('Walk', 10, 60, '0', [4, 4])
        build_itinerary(self.trip)
        response = self.client.post(self.build_url())
        self.assertRedirects(
            response, reverse('web:itinerary', args=[self.trip.slug]),
            fetch_redirect_response=False,
        )
        itinerary = Itinerary.objects.get()
        self.assertIsNotNone(itinerary.approved_at)
        self.assertEqual(itinerary.approved_by, self.organizer)

    def test_constraints_need_a_final_destination(self):
        self.trip.final_destination = None
        self.trip.save()
        response = self.client.get(self.constraints_url())
        self.assertRedirects(
            response, reverse('web:decisions', args=[self.trip.slug]),
            fetch_redirect_response=False,
        )

    def test_pages_work_before_a_build_and_after_an_empty_one(self):
        self.assertContains(self.client.get(self.build_url()), 'Not built yet.')
        self.activity('Unscored', 10, 60, '0', [])
        build_itinerary(self.trip)
        self.assertContains(self.client.get(self.build_url()), 'No activity fit the limits')
        itinerary_page = self.client.get(reverse('web:itinerary', args=[self.trip.slug]))
        self.assertContains(itinerary_page, 'No plans yet.')
