from collections import defaultdict
from decimal import Decimal
import hashlib
import secrets

from django.shortcuts import get_object_or_404
from django.utils import timezone

from trips.itinerary_builder import activity_meta, format_day, format_hours
from trips.models import (
    ConstraintKind,
    Itinerary,
    ReadOnlyShareLink,
    Trip,
    TripInvitation,
)

from .forms import day_hour_choices, pinnable_activities


def money(value, currency):
    return f'{value:,.2f} {currency}'.replace('.00 ', ' ')


def short_date(value):
    return f'{value:%b} {value.day}'


def trip_for_slug(slug):
    return get_object_or_404(
        Trip.objects.prefetch_related('participants', 'destinations'),
        slug=slug,
    )


def trip_context(trip):
    destination = trip.final_destination
    participants = list(trip.participants.all())
    return {
        'slug': trip.slug,
        'name': trip.name,
        'destination': destination.city if destination else 'Destination pending',
        'country': destination.country if destination else '',
        'tagline': trip.description,
        'dates': f'{short_date(trip.departure_date)}–{trip.return_date.day}',
        'dates_long': (
            f'{short_date(trip.departure_date)}–{trip.return_date.day}, '
            f'{trip.return_date.year}'
        ),
        'dates_note': f'{(trip.return_date - trip.departure_date).days} nights',
        'countdown': '',
        # The budget is set per person (total / expected group size), so show
        # that: multiplying by who has joined so far would understate it.
        'budget': f'{money(trip.budget_per_person, trip.currency)} / person',
        'budget_note': (
            f'{money(trip.total_budget, trip.currency)} for the '
            f'{len(participants)} '
            f'{"person" if len(participants) == 1 else "people"} in so far'
        ),
        'decisions_settled': (
            trip.destinations.filter(status='approved').count()
            + trip.accommodation_proposals.filter(status='approved').count()
            + trip.transfer_proposals.filter(status='approved').count()
            + int(trip.final_destination_id is not None)
        ),
        'decisions_total': (
            trip.destinations.count()
            + trip.accommodation_proposals.count()
            + trip.transfer_proposals.count()
            + 1
        ),
        'photo': destination.city.lower() if destination else 'default',
        'friends': [
            {
                'name': user.get_full_name() or user.username,
                'initials': ''.join(
                    part[0] for part in (user.first_name, user.last_name) if part
                ).upper()[:2],
                'is_me': False,
            }
            for user in participants
        ],
    }


def user_initials(user):
    initials = ''.join(
        part[0] for part in (user.first_name, user.last_name) if part
    ).upper()[:2]
    return initials or user.get_username()[:1].upper()


def user_context(user):
    return {
        'name': user.get_full_name() or user.username,
        'initials': user_initials(user),
    }


def itinerary_context(trip):
    itinerary = (
        Itinerary.objects.filter(destination_id=trip.final_destination_id).first()
        if trip.final_destination_id
        else None
    )
    if itinerary is None or not itinerary.items.exists():
        # Nothing built yet, or a build where no activity fit.
        return {
            'eyebrow': trip.final_destination.city if itinerary else 'Itinerary',
            'title': 'No plans yet.',
            'lede': 'The itinerary fills in once the organizer builds it.',
            'days': [],
            'day_title': '',
            'day_status': (
                'Approved' if itinerary and itinerary.approved_at else 'Draft'
            ),
            'entries': [],
            'gap_label': 'Time between plans',
            'nudge': {
                'title': 'Final destination',
                'note': trip.final_destination.city if itinerary else 'Not chosen yet',
            },
        }
    entries_by_day = defaultdict(list)
    for item in itinerary.items.select_related('activity'):
        entries_by_day[item.start_at.date()].append({
            'time': item.start_at.strftime('%H:%M'),
            'title': item.activity.name,
            'place': item.activity.description,
            'meta': (
                f'{item.duration_minutes} minutes · '
                f'{money(item.activity.estimated_cost, trip.currency)}'
            ),
            'icon': 'pin',
        })

    ordered_days = sorted(entries_by_day.items())
    days = [
        {
            'num': day.day,
            'weekday': day.strftime('%a'),
            'note': f'{len(entries)} plans',
            'active': index == 0,
        }
        for index, (day, entries) in enumerate(ordered_days)
    ]
    first_day, first_entries = ordered_days[0]
    return {
        'eyebrow': f'{trip.final_destination.city} · {short_date(first_day)}',
        'title': 'The agreed itinerary.',
        'lede': 'Activities selected for the final destination.',
        'days': days,
        'day_title': first_day.strftime('%A, %B ') + str(first_day.day),
        'day_status': 'Approved' if itinerary.approved_at else 'Draft',
        'entries': first_entries,
        'gap_label': 'Time between plans',
        'nudge': {
            'title': 'Final destination selected',
            'note': trip.final_destination.city,
        },
    }


def money_context(trip):
    expenses = list(
        trip.expenses.select_related('paid_by').prefetch_related('shares__user')
    )
    spent = sum((expense.amount for expense in expenses), Decimal('0.00'))
    allocated = sum(
        (
            share.amount_owed
            for expense in expenses
            for share in expense.shares.all()
            if share.user_id == trip.organizer_id
        ),
        Decimal('0.00'),
    )
    return {
        'money': {
            'spent': money(spent, trip.currency),
            'budget': money(trip.total_budget, trip.currency),
            'remaining': f'{money(trip.total_budget - spent, trip.currency)} remaining',
            'spent_pct': int((spent / trip.total_budget) * 100)
            if trip.total_budget else 0,
            'your_share': money(allocated, trip.currency),
            'your_share_note': 'Allocated expenses for the current participant',
            'position': {
                'label': 'Recorded share',
                'amount': money(allocated, trip.currency),
                'note': 'Calculated from the selected participants.',
            },
        },
        'expenses': [
            {
                'name': expense.description,
                'by': expense.paid_by.get_full_name() or expense.paid_by.username,
                'initials': ''.join(
                    part[0] for part in (
                        expense.paid_by.first_name,
                        expense.paid_by.last_name,
                    ) if part
                ).upper()[:2],
                'date': expense.occurred_at.strftime('%a, %b ') + str(expense.occurred_at.day),
                'amount': money(expense.amount, trip.currency),
                'split': f'{expense.shares.count()} participants',
                'everyone': expense.shares.count() == trip.participants.count(),
                'icon': 'wallet',
            }
            for expense in expenses
        ],
    }


def balances_context(trip):
    balances = defaultdict(lambda: Decimal('0.00'))
    for expense in trip.expenses.prefetch_related('shares'):
        balances[expense.paid_by_id] += expense.amount
        for share in expense.shares.all():
            balances[share.user_id] -= share.amount_owed

    users = {user.id: user for user in trip.participants.all()}
    return [
        {
            'name': users[user_id].get_full_name() or users[user_id].username,
            'amount': money(abs(amount), trip.currency),
            'direction': 'gets back' if amount > 0 else 'owes',
        }
        for user_id, amount in balances.items()
        if amount
    ]


def _mean_score(activity):
    scores = [score.score for score in activity.scores.all()]
    return sum(scores) / len(scores) if scores else None


def constraints_context(trip, form):
    """The constraints page: what can be pinned and the current limits (FR-21)."""
    constraints = list(trip.itinerary_constraints.filter(is_active=True))
    pinned = {
        constraint.activity_id
        for constraint in constraints
        if constraint.kind == ConstraintKind.MUST_INCLUDE
    }
    if form.is_bound:
        pinned = {int(value) for value in form.data.getlist('must_have') if value.isdigit()}
    day_budget = next(
        (
            constraint.amount
            for constraint in constraints
            if constraint.kind == ConstraintKind.DAILY_BUDGET
        ),
        None,
    )
    must_have = []
    for activity in pinnable_activities(trip).prefetch_related('scores'):
        start = timezone.localtime(activity.start_at)
        mean = _mean_score(activity)
        meta = activity_meta(
            start,
            activity.duration_minutes,
            int(activity.estimated_cost * 100),
            trip.currency,
        )
        must_have.append({
            'id': activity.pk,
            'name': activity.name,
            'meta': f'{meta} · score {mean:.1f}' if mean is not None else f'{meta} · not scored',
            'pinned': activity.pk in pinned,
        })
    return {
        'must_have': must_have,
        'day_budget': (
            form.data.get('day_budget', '') if form.is_bound
            else (f'{day_budget:f}'.removesuffix('.00') if day_budget else '')
        ),
        'day_hours': (
            int(form.data['day_hours'])
            if form.is_bound and form.data.get('day_hours', '').isdigit()
            else trip.day_hours
        ),
        'hour_choices': [
            {'value': hours, 'label': f'{hours} h', 'note': note}
            for hours, note in day_hour_choices(trip)
        ],
        'currency': trip.currency,
        'voting_open': trip.voting_closed_at is None,
        'notes': [
            {'title': constraint.title, 'description': constraint.description}
            for constraint in constraints
            if constraint.kind == ConstraintKind.NOTE
        ],
    }


def build_context(trip):
    """The built itinerary with the reason each activity is in or out (FR-22)."""
    empty = {
        'eyebrow': 'Itinerary build',
        'meters': [],
        'score': None,
        'included': [],
        'excluded': [],
        'status': '',
        'built': False,
    }
    if not trip.final_destination_id:
        return {
            **empty,
            'title': 'No final destination yet.',
            'lede': 'The build runs once the organizer picks the final destination.',
        }
    itinerary = Itinerary.objects.filter(destination_id=trip.final_destination_id).first()
    if itinerary is None or (
        itinerary.generated_at is None and not itinerary.items.exists()
    ):
        return {
            **empty,
            'title': 'Not built yet.',
            'lede': 'The organizer builds the itinerary from the build constraints.',
        }

    items = list(
        itinerary.items.select_related('activity').prefetch_related('activity__scores')
    )
    included = []
    total_score = 0
    spent = Decimal('0.00')
    minutes_by_day = defaultdict(int)
    for item in items:
        start = timezone.localtime(item.start_at)
        mean = _mean_score(item.activity)
        total_score += mean or 0
        spent += item.activity.estimated_cost
        minutes_by_day[start.date()] += item.duration_minutes
        included.append({
            'time': start.strftime('%H:%M'),
            'photo': 'default',
            'name': item.activity.name,
            'meta': activity_meta(
                start,
                item.duration_minutes,
                int(item.activity.estimated_cost * 100),
                trip.currency,
            ),
            'reason': item.reason,
            'score': f'{mean:.1f}' if mean is not None else '—',
        })

    budget = trip.total_budget
    day_limit = trip.day_hours * 60
    busiest_day, busiest = max(
        minutes_by_day.items(), key=lambda pair: pair[1], default=(None, 0),
    )
    status = 'Approved' if itinerary.approved_at else 'Draft'
    built_at = itinerary.generated_at or itinerary.updated_at
    return {
        **empty,
        'eyebrow': (
            f'{trip.final_destination.city} · {status} · built '
            f'{short_date(timezone.localtime(built_at))}'
        ),
        'title': 'Why each activity is in or out.',
        'lede': (
            'The build picks the set with the highest total group score that '
            'fits the budget and the hours in a day.'
            + (
                ' Voting is still open, so scores can change: build again '
                'once voting is closed.'
                if trip.voting_closed_at is None else ''
            )
        ),
        'meters': [
            {
                'label': 'Activity budget',
                'value': f'{money(spent, trip.currency)} of {money(budget, trip.currency)}',
                'pct': min(100, int(spent * 100 / budget)) if budget else 0,
                'note': f'{money(budget - spent, trip.currency)} left',
            },
            {
                'label': 'Busiest day',
                'value': f'{format_hours(busiest)} of {format_hours(day_limit)}',
                'pct': min(100, busiest * 100 // day_limit),
                'note': format_day(busiest_day) if busiest_day else 'No plans yet',
            },
        ],
        'score': {
            'label': 'Total group score',
            'value': f'{total_score:.1f}',
            'note': f'Sum of the average scores of {len(items)} activit'
                    f'{"y" if len(items) == 1 else "ies"}',
        },
        'included': included,
        'excluded': [{'photo': 'default', **entry} for entry in itinerary.excluded],
        'status': status,
        'built': True,
    }


def create_share_token(trip, user):
    token = secrets.token_urlsafe(24)
    ReadOnlyShareLink.objects.create(
        trip=trip,
        created_by=user,
        token_hash=hashlib.sha256(token.encode()).hexdigest(),
    )
    return token


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def create_invitation(trip, user, email=''):
    """A new invite (FR-06). Only the hash is stored; the raw token is returned
    once, to be put in an email or shown as the group link."""
    token = secrets.token_urlsafe(24)
    TripInvitation.objects.create(
        trip=trip, created_by=user, email=email, token_hash=token_hash(token),
    )
    return token
