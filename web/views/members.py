"""Leaving a trip (SCRUM-12) and removing a member from it (SCRUM-13).

Both end the same way: the person stops being a participant, so every trip
page answers them with a 404 (R-04), and their votes and scores on this trip
are deleted so they no longer count towards the group's results. What they
proposed or paid for stays: it is part of the trip's history.
"""

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render

from trips.models import (
    AccommodationVote,
    ActivityScore,
    DestinationVote,
    TransferVote,
    TripParticipant,
)

from .common import _shell_for_trip, _trip_for_member


def _name(user):
    return user.get_full_name() or user.get_username()


def drop_member(trip, user):
    """Take `user` out of `trip`, along with every vote they cast on it.

    Returns how many votes and scores were deleted.
    """
    with transaction.atomic():
        deleted = 0
        for queryset in (
            DestinationVote.objects.filter(destination__trip=trip, user=user),
            ActivityScore.objects.filter(activity__destination__trip=trip, user=user),
            AccommodationVote.objects.filter(trip=trip, user=user),
            TransferVote.objects.filter(trip=trip, user=user),
        ):
            deleted += queryset.delete()[0]
        TripParticipant.objects.filter(trip=trip, user=user).delete()
    return deleted


def _vote_count(trip, user):
    return (
        DestinationVote.objects.filter(destination__trip=trip, user=user).count()
        + ActivityScore.objects.filter(activity__destination__trip=trip, user=user).count()
        + AccommodationVote.objects.filter(trip=trip, user=user).count()
        + TransferVote.objects.filter(trip=trip, user=user).count()
    )


def _confirm_page(request, trip, member, copy):
    votes = _vote_count(trip, member)
    votes_note = (
        copy['votes_note'].format(n=votes, s='' if votes == 1 else 's')
        if votes else copy['no_votes_note']
    )
    context = _shell_for_trip('overview', trip)
    context.update({
        'nav_section': 'trips',
        'copy': copy,
        'votes_note': votes_note,
    })
    return render(request, 'web/trips/member_confirm.html', context)


def leave_trip(request, slug):
    """A participant leaves a trip (SCRUM-12). The organizer can't."""
    trip = _trip_for_member(slug, request.user)
    if trip.organizer_id == request.user.pk:
        messages.error(request, 'You organize this trip, so you can’t leave it.')
        return redirect('web:trip_overview', slug=trip.slug)

    if request.method == 'POST':
        drop_member(trip, request.user)
        messages.success(request, f'You left {trip.name}.')
        return redirect('web:trips')

    return _confirm_page(request, trip, request.user, {
        'eyebrow': 'Leave the group',
        'title': f'Leave {trip.name}?',
        'lede': 'You’ll lose access to this trip: its decisions, itinerary and expenses.',
        'votes_note': 'Your {n} vote{s} and score{s} will be deleted and stop counting.',
        'no_votes_note': 'You haven’t voted on anything yet.',
        'keeps_note': 'Your proposals and expenses stay with the trip.',
        'back': 'Stay in the group',
        'submit': 'Leave group',
    })


def remove_member(request, slug, user_id):
    """The organizer removes someone from the trip (SCRUM-13)."""
    trip = _trip_for_member(slug, request.user)
    if trip.organizer_id != request.user.pk:
        raise Http404('Only the organizer can remove members.')
    if user_id == request.user.pk:
        messages.error(request, 'You can’t remove yourself: you organize this trip.')
        return redirect('web:trip_overview', slug=trip.slug)
    member = get_object_or_404(
        get_user_model().objects.filter(trips=trip),
        pk=user_id,
    )

    if request.method == 'POST':
        drop_member(trip, member)
        messages.success(request, f'{_name(member)} is no longer in {trip.name}.')
        return redirect('web:trip_overview', slug=trip.slug)

    return _confirm_page(request, trip, member, {
        'eyebrow': 'Remove a member',
        'title': f'Remove {_name(member)}?',
        'lede': f'They’ll lose access to {trip.name}: its decisions, itinerary and expenses.',
        'votes_note': 'Their {n} vote{s} and score{s} will be deleted and stop counting.',
        'no_votes_note': 'They haven’t voted on anything yet.',
        'keeps_note': 'Their proposals and expenses stay with the trip.',
        'back': 'Keep them',
        'submit': 'Remove member',
    })
