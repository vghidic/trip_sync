"""Generating a trip's itinerary from its votes, and saving it.

The algorithm itself is in ``planner.algorithm``. This module turns the trip's
activities into candidates, runs it, and stores the result in the existing
``Itinerary`` / ``ItineraryItem`` models, so the itinerary and share pages
show it as they are.
"""

from dataclasses import dataclass
from datetime import timedelta
from decimal import ROUND_FLOOR
from fractions import Fraction

from django.db import transaction
from django.utils import timezone

from trips.models import Itinerary, ItineraryItem, ProposalStatus

from .algorithm import Candidate, Limits, PlanError, activity_meta, choose, explain
from .models import ItineraryPlan


def cents(amount):
    return int((amount * 100).to_integral_value(rounding=ROUND_FLOOR))


def plan_for(trip):
    """The trip's planner settings; unsaved defaults until the organizer saves them."""
    return ItineraryPlan.objects.filter(trip=trip).first() or ItineraryPlan(trip=trip)


def limits_for(trip, plan):
    return Limits(
        # R-01: an activity's estimated cost is its total for the group, so it
        # is compared with the group's budget (per person × participants).
        budget=cents(trip.total_budget),
        day_minutes=plan.day_hours * 60,
        day_budget=cents(plan.daily_budget) if plan.daily_budget is not None else None,
        currency=trip.currency,
    )


@dataclass(frozen=True)
class Result:
    chosen: tuple           # Candidates, by start time
    reasons: dict           # candidate id -> why it is in or out
    excluded: list          # entries in the format of ItineraryPlan.excluded
    limits: Limits


def _excluded_entry(pk, name, start, minutes, cost, score, reason, currency):
    """One left-out activity; ``score`` is None when nobody scored it."""
    return {
        'activity': pk,
        'name': name,
        'meta': activity_meta(start, minutes, cost, currency),
        'score': f'{float(score):.1f}' if score is not None else '—',
        'reason': reason,
    }


def compute(trip, plan):
    """Choose the activities for the trip's final destination. Writes nothing."""
    destination = trip.final_destination
    if destination is None:
        raise PlanError('Choose the final destination before generating the itinerary.')

    limits = limits_for(trip, plan)
    pinned = set(plan.pinned.values_list('pk', flat=True)) if plan.pk else set()

    candidates = []
    left_out = []   # (start, entry) for activities that never reach the search
    # Only approved activities can be scored (SCRUM-18, SCRUM-19), so only they
    # can be chosen. Pending and rejected ones are still listed so the group
    # sees why they are out; deleted ones (REMOVED) are gone for everyone.
    activities = (
        destination.activity_proposals
        .filter(status__in=[
            ProposalStatus.PROPOSED,
            ProposalStatus.APPROVED,
            ProposalStatus.REJECTED,
        ])
        .prefetch_related('scores')
        .order_by('start_at', 'pk')
    )
    for activity in activities:
        start = timezone.localtime(activity.start_at)
        scores = [score.score for score in activity.scores.all()]
        mean = Fraction(sum(scores), len(scores)) if scores else None
        cost = cents(activity.estimated_cost)
        reason = None
        if activity.status == ProposalStatus.REJECTED:
            reason = (
                f'Rejected by the organizer: “{activity.rejection_reason}”'
                if activity.rejection_reason else 'Rejected by the organizer.'
            )
        elif activity.status == ProposalStatus.PROPOSED:
            reason = 'Awaiting the organizer’s review, so it could not be scored yet.'
        elif not trip.departure_date <= start.date() <= trip.return_date:
            reason = 'Falls outside the trip dates.'
        elif not scores and activity.pk not in pinned:
            # R-12: an activity nobody scored is not weighed.
            reason = 'Nobody has scored it yet, so it cannot be weighed.'
        if reason:
            left_out.append((start, _excluded_entry(
                activity.pk, activity.name, start, activity.duration_minutes,
                cost, mean, reason, trip.currency,
            )))
            continue
        candidates.append(Candidate(
            id=activity.pk,
            name=activity.name,
            start=start,
            end=start + timedelta(minutes=activity.duration_minutes),
            day=start.date(),
            minutes=activity.duration_minutes,
            cost=cost,
            score=mean if mean is not None else Fraction(0),
            votes=len(scores),
            pinned=activity.pk in pinned,
        ))

    chosen = choose(candidates, limits)
    reasons = explain(candidates, chosen, limits)
    picked = {candidate.id for candidate in chosen}
    for candidate in candidates:
        if candidate.id not in picked:
            left_out.append((candidate.start, _excluded_entry(
                candidate.id, candidate.name, candidate.start, candidate.minutes,
                candidate.cost, candidate.score if candidate.votes else None,
                reasons[candidate.id], trip.currency,
            )))
    left_out.sort(key=lambda pair: (pair[0], pair[1]['activity']))
    return Result(
        chosen=chosen,
        reasons=reasons,
        excluded=[entry for _, entry in left_out],
        limits=limits,
    )


@transaction.atomic
def generate(trip, plan, user):
    """Run the algorithm and save the result as the destination's draft itinerary.

    Returns ``(result, itinerary)``. When no activity fits, nothing is saved
    and ``itinerary`` is None: the itinerary page needs at least one item.
    """
    result = compute(trip, plan)
    if not result.chosen:
        return result, None

    itinerary, _ = Itinerary.objects.get_or_create(destination=trip.final_destination)
    itinerary.items.all().delete()
    positions = {}
    items = []
    for candidate in result.chosen:
        position = positions.get(candidate.day, 0)
        positions[candidate.day] = position + 1
        items.append(ItineraryItem(
            itinerary=itinerary,
            activity_id=candidate.id,
            start_at=candidate.start,
            duration_minutes=candidate.minutes,
            position=position,
            reason=result.reasons[candidate.id],
        ))
    ItineraryItem.objects.bulk_create(items)
    # A new itinerary is a draft: an earlier approval no longer applies.
    itinerary.approved_at = None
    itinerary.approved_by = None
    itinerary.save()

    plan.generated_at = timezone.now()
    plan.generated_by = user
    plan.excluded = result.excluded
    plan.save()
    return result, itinerary


def approve(trip, user):
    """FR-25: the organizer approves the generated itinerary. Returns it, or None."""
    itinerary = Itinerary.objects.filter(destination_id=trip.final_destination_id).first()
    if itinerary is None or not itinerary.items.exists():
        return None
    if itinerary.approved_at is None:
        itinerary.approved_at = timezone.now()
        itinerary.approved_by = user
        itinerary.save(update_fields=['approved_at', 'approved_by', 'updated_at'])
    return itinerary
