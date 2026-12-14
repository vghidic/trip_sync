"""Invitation, joining, and itinerary-sharing views."""

from django.contrib import messages
from django.contrib.auth.decorators import login_not_required
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse

from trips.models import ReadOnlyShareLink, TripInvitation, TripParticipant

from ..db_context import (
    create_share_token,
    itinerary_context,
    token_hash,
    trip_context,
    user_initials,
)
from ..ui_data import ui
from .accounts import _account_form, _complete_account
from .common import _shell_for_trip, _trip_for_member


def _live_invitation(token):
    """The invitation behind a link, if it can still be used."""
    invitation = (
        TripInvitation.objects.select_related(
            'trip',
            'created_by',
        )
        .filter(token_hash=token_hash(token))
        .first()
    )
    if invitation is None or not invitation.is_active:
        return None
    return invitation


def _join_trip(token, user):
    """Add the user to the trip the invite link belongs to, if it is live.

    Returns True when they were added, False when they were already in (a
    member is never added twice) or the link no longer works.
    """
    invitation = _live_invitation(token)
    if invitation is None:
        return False
    _, created = TripParticipant.objects.get_or_create(
        trip=invitation.trip, user=user,
    )
    return created


def _join_signed_in(request, token, invitation):
    """The invite link opened by someone who is already signed in (SCRUM-11).

    No account form: one button to accept. Someone already in the group is
    sent straight to it.
    """
    trip = invitation.trip
    if trip.participants.filter(pk=request.user.pk).exists():
        messages.info(request, f'You’re already in {trip.name}.')
        return redirect('web:trip_overview', slug=trip.slug)

    if request.method == 'POST':
        _join_trip(token, request.user)
        return redirect('web:join_welcome', token=token)

    join_data = _join_context(invitation)
    return render(request, 'web/invitations/join.html', {
        'trip': trip_context(trip),
        'join': join_data,
        'mode': 'accept',
        'variant': join_data['accept'],
        'signed_in_as': request.user.get_full_name() or request.user.email,
    })


def _join_context(invitation):
    inviter = invitation.created_by
    return dict(
        ui._join(invitation.trip),
        inviter={
            'name': inviter.get_full_name() or inviter.email,
            'initials': user_initials(inviter),
            'role': 'Organizer'
            if inviter.pk == invitation.trip.organizer_id
            else 'Participant',
        },
    )


@login_not_required
def join(request, token, mode='signup'):
    """The invite link (FR-07), with the account step it needs (FR-01, FR-02).

    `mode` picks between creating an account and signing in; both land in the
    same place.
    """
    if mode not in ('signup', 'signin'):
        raise Http404('Unknown mode')
    invitation = _live_invitation(token)
    if invitation is None:
        return redirect('web:join_expired')
    if request.user.is_authenticated:
        return _join_signed_in(request, token, invitation)

    form = _account_form(request, mode)
    if request.method == 'POST' and form.is_valid():
        user = _complete_account(request, form, mode)
        _join_trip(token, user)
        return redirect('web:join_welcome', token=token)

    other = 'signin' if mode == 'signup' else 'signup'
    alt = ('web:join_signin', [token]) if other == 'signin' else ('web:join', [token])

    join_data = _join_context(invitation)
    context = {
        'form': form,
        'trip': trip_context(invitation.trip),
        'join': join_data,
        'mode': mode,
        'variant': join_data[mode],
        'alt_url': reverse(alt[0], args=alt[1]),
    }
    return render(request, 'web/invitations/join.html', context)


@login_not_required
def join_expired(request):
    """A revoked or replaced link (NFR-02) is a dead end, not an error page."""
    return render(request, 'web/invitations/join_expired.html', {'expired': ui.JOIN['expired']})


@login_not_required
def join_welcome(request, token):
    """The moment after joining: what the group is already waiting on."""
    invitation = (
        TripInvitation.objects.select_related('trip', 'created_by')
        .filter(
            token_hash=token_hash(token),
        )
        .first()
    )
    if invitation is None:
        return redirect('web:join_expired')
    return render(
        request,
        'web/invitations/join_welcome.html',
        {
            'trip': trip_context(invitation.trip),
            'welcome': _join_context(invitation)['welcome'],
        },
    )


def share_manage(request, slug):
    """Make, inspect or revoke the read-only link (FR-09, NFR-02)."""
    trip = _trip_for_member(slug, request.user)
    token = (
        create_share_token(trip, trip.organizer) if request.method == 'POST' else None
    )
    context = _shell_for_trip('itinerary', trip)
    context.update(
        {
            'nav_section': 'trips',
            'share': {
                'title': 'Share the itinerary',
                'lede': 'A read-only view for anyone with the link.',
                'token': token or '',
                'link': f'/share/{token}/' if token else '',
                'created': 'Created just now' if token else 'No new link generated',
                'views': 'Read-only access',
                'shown': ['Final destination', 'Approved itinerary'],
                'hidden': ['Votes', 'Expenses'],
                'revoke_note': 'The token is shown only once when the link is created.',
            },
        }
    )
    return render(request, 'web/sharing/share_manage.html', context)


@login_not_required
def share_view(request, token):
    """What a visitor sees: the approved itinerary, and nothing else (R-06)."""
    link = (
        ReadOnlyShareLink.objects.select_related('trip')
        .filter(
            token_hash=token_hash(token),
        )
        .first()
    )
    if link is None or not link.is_active:
        return redirect('web:share_expired')
    return render(
        request,
        'web/sharing/share_view.html',
        {
            'shared': {
                'trip': trip_context(link.trip),
                'itinerary': itinerary_context(link.trip),
            },
        },
    )


@login_not_required
def share_expired(request):
    """A revoked link shows the visitor nothing about the trip."""
    return render(request, 'web/sharing/share_expired.html', {'expired': ui.SHARE['expired']})
