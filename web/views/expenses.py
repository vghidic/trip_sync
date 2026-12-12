"""Trip expense and balance views."""

from django.shortcuts import redirect, render

from ..db_context import (
    balances_context,
    itinerary_context,
    money_context,
)
from ..ui_data import ui
from .common import _shell_for_trip, _trip_for_member


def itinerary_map(request, slug):
    """The same day, drawn: the stay, the stops and the line between them."""
    trip = _trip_for_member(slug, request.user)
    context = _shell_for_trip('itinerary', trip)
    context.update(
        {
            'nav_section': 'trips',
            'itinerary': itinerary_context(trip),
            'map': ui.ITINERARY_MAP,
            'view': 'map',
        }
    )
    return render(request, 'web/itinerary/itinerary_map.html', context)


def money(request, slug):
    """What the trip has cost and where your share stands (FR-28)."""
    trip = _trip_for_member(slug, request.user)
    context = _shell_for_trip('money', trip)
    context.update(
        {
            'nav_section': 'trips',
            **money_context(trip),
        }
    )
    return render(request, 'web/expenses/money.html', context)


def expense_new(request, slug):
    """Record something you paid for, and who it was for (FR-27)."""
    trip = _trip_for_member(slug, request.user)
    if request.method == 'POST':
        return redirect('web:money', slug=slug)

    context = _shell_for_trip('money', trip)
    context.update(
        {
            'nav_section': 'trips',
            'expense': ui.NEW_EXPENSE,
        }
    )
    return render(request, 'web/expenses/expense_new.html', context)


def balances(request, slug):
    """Who owes whom, and the fewest payments that settle it (FR-29)."""
    trip = _trip_for_member(slug, request.user)
    context = _shell_for_trip('money', trip)
    context.update(
        {
            'nav_section': 'trips',
            'balances': balances_context(trip),
            **money_context(trip),
        }
    )
    return render(request, 'web/expenses/balances.html', context)
