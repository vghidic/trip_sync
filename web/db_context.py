from collections import defaultdict
from decimal import Decimal
import hashlib
import secrets

from django.contrib.auth import get_user_model
from django.shortcuts import get_object_or_404
from django.urls import reverse

from trips.models import (
    AccommodationProposal,
    ProposalStatus,
    ReadOnlyShareLink,
    TransferProposal,
    Trip,
    TripInvitation,
)

# Proposals still in the running. Rejected and deleted ones are out of the
# decisions count and the itinerary build.
OPEN_STATUSES = [ProposalStatus.PROPOSED, ProposalStatus.APPROVED]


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
            trip.destinations.filter(status=ProposalStatus.APPROVED).count()
            + AccommodationProposal.objects.filter(
                trip=trip,
                status=ProposalStatus.APPROVED,
            ).count()
            + TransferProposal.objects.filter(
                trip=trip,
                status=ProposalStatus.APPROVED,
            ).count()
            + int(trip.final_destination_id is not None)
        ),
        'decisions_total': (
            trip.destinations.filter(status__in=OPEN_STATUSES).count()
            + AccommodationProposal.objects.filter(
                trip=trip,
                status__in=OPEN_STATUSES,
            ).count()
            + TransferProposal.objects.filter(
                trip=trip,
                status__in=OPEN_STATUSES,
            ).count()
            + 1
        ),
        'photo': destination.city.lower() if destination else 'default',
        'friends': [
            {
                'id': user.pk,
                'is_organizer': user.pk == trip.organizer_id,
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


def final_logistics_context(trip, include_costs=True, include_descriptions=True):
    if trip.final_destination_id is None:
        return {'accommodation': None, 'transfers': []}

    accommodation = trip.final_accommodation
    if (
        accommodation
        and accommodation.destination_id != trip.final_destination_id
    ):
        accommodation = None

    stay = None
    if accommodation:
        stay = {
            'name': accommodation.name,
            'address': accommodation.address,
        }
        if include_descriptions:
            stay['description'] = accommodation.description
        if include_costs:
            stay['cost'] = money(accommodation.estimated_cost, trip.currency)

    transfers = []
    for transfer in trip.final_transfers.filter(
        destination_id=trip.final_destination_id,
    ).order_by('name', 'pk'):
        item = {
            'name': transfer.name,
            'route': transfer.route,
            'duration': (
                f'{transfer.duration_minutes} min'
                if transfer.duration_minutes else ''
            ),
        }
        if include_descriptions:
            item['description'] = transfer.description
        if include_costs:
            item['cost'] = money(transfer.estimated_cost, trip.currency)
        transfers.append(item)

    return {'accommodation': stay, 'transfers': transfers}


def _empty_itinerary_context(trip, lede, nudge):
    return {
        'eyebrow': (
            trip.final_destination.city if trip.final_destination else 'Itinerary'
        ),
        'title': 'No itinerary yet.',
        'lede': lede,
        'days': [],
        'day_status': '',
        'entries': [],
        'gap_label': 'Time between plans',
        'nudge': nudge,
        'logistics': final_logistics_context(trip),
    }


def itinerary_context(trip):
    destination = trip.final_destination
    if destination is None:
        return _empty_itinerary_context(
            trip,
            'The group has not chosen a final destination yet.',
            {
                'title': 'Choose a destination',
                'note': 'Settle where you are going before planning the days.',
                'url': reverse('web:decisions', args=[trip.slug]),
                'icon': 'pin',
            },
        )

    build_nudge = {
        'title': 'Build the itinerary',
        'note': destination.city,
        'url': reverse('planner:itinerary', args=[trip.slug]),
        'icon': 'list',
    }
    itinerary = getattr(destination, 'itinerary', None)
    if itinerary is None:
        return _empty_itinerary_context(
            trip, 'The itinerary has not been built yet.', build_nudge,
        )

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
    if not ordered_days:
        return _empty_itinerary_context(
            trip, 'No activities have been scheduled yet.', build_nudge,
        )
    days = [
        {
            'note': f'{len(entries)} plans',
            'title': day.strftime('%A, %B ') + str(day.day),
            'entries': entries,
        }
        for day, entries in ordered_days
    ]
    return {
        'eyebrow': destination.city,
        'title': 'The agreed itinerary.',
        'lede': 'Activities selected for the final destination.',
        'days': days,
        'day_status': 'Approved' if itinerary.approved_at else 'Draft',
        'entries': [
            entry
            for _, day_entries in ordered_days
            for entry in day_entries
        ],
        'gap_label': 'Time between plans',
        'logistics': final_logistics_context(trip),
        'nudge': {
            'title': 'Final destination selected',
            'note': destination.city,
            'url': reverse('web:itinerary_map', args=[trip.slug]),
            'icon': 'pin',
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

    # Not just current participants: someone who left or was removed keeps
    # the expenses they paid or shared, so they still appear here.
    users = {
        user.id: user
        for user in get_user_model().objects.filter(pk__in=balances.keys())
    }
    return [
        {
            'name': users[user_id].get_full_name() or users[user_id].username,
            'amount': money(abs(amount), trip.currency),
            'direction': 'gets back' if amount > 0 else 'owes',
        }
        for user_id, amount in balances.items()
        if amount
    ]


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
