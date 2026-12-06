"""Shared helpers for the web views."""

from django.http import Http404
from django.shortcuts import get_object_or_404

from trips.models import Trip

from ..db_context import trip_context


def _segments(done, total):
    """Progress bar as a list of filled/empty segments the template can loop."""
    return [i < done for i in range(total)]


def _shell(active_tab=''):
    """Context every screen needs, backed by the seeded database."""
    trip = Trip.objects.order_by('id').first()
    if trip is None:
        raise Http404('No trips found. Run seed_demo_data first.')
    return {
        'trip': trip_context(trip),
        'active_tab': active_tab,
    }


def _shell_for_trip(active_tab, trip):
    return {
        'trip': trip_context(trip),
        'active_tab': active_tab,
    }


def _trip_for_member(slug, user):
    return get_object_or_404(
        Trip.objects.filter(participants=user),
        slug=slug,
    )
