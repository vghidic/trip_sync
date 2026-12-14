"""The algorithm on plain values: optimal, within every limit, explained."""

import itertools
import random
from datetime import datetime, timedelta
from fractions import Fraction

from django.test import SimpleTestCase

from planner.algorithm import Candidate, Limits, PlanError, choose, explain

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

    def test_overlapping_pins_cannot_be_generated(self):
        a = cand('A', 19, 10, 120, 0, 3, pinned=True)
        b = cand('B', 19, 11, 60, 0, 3, pinned=True)
        with self.assertRaisesMessage(PlanError, '“A” and “B” are both pinned'):
            choose([a, b], limits(100))

    def test_pins_over_the_budget_cannot_be_generated(self):
        a = cand('A', 19, 10, 60, 80, 3, pinned=True)
        b = cand('B', 20, 10, 60, 80, 3, pinned=True)
        with self.assertRaisesMessage(PlanError, 'pinned activities cost 160 EUR'):
            choose([a, b], limits(100))

    def test_ties_go_to_the_cheaper_set(self):
        dear = cand('Dear', 19, 10, 60, 50, 4)
        cheap = cand('Cheap', 19, 10, 60, 10, 4)
        self.assertEqual(names(choose([dear, cheap], limits(100))), {'Cheap'})

    def test_an_overnight_activity_cannot_overlap_the_next_morning(self):
        late = cand('Late', 19, 22, 240, 0, 5)       # until 02:00 on the 20th
        early = cand('Early', 20, 1, 60, 0, 4)
        self.assertEqual(names(choose([late, early], limits(100))), {'Late'})

    def test_no_candidates_gives_an_empty_plan(self):
        self.assertEqual(choose([], limits(100)), ())

    def test_matches_an_exhaustive_search(self):
        """The result is optimal and never breaks a limit (NFR-04)."""
        rng = random.Random(20261211)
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
                with self.assertRaises(PlanError):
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
