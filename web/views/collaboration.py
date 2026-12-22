"""Invitation, joining, and itinerary-sharing views."""

from django.contrib import messages
from django.contrib.auth.decorators import login_not_required
from django.db import transaction
from django.db.models import Q
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone

from trips.models import (
    Itinerary,
    ReadOnlyShareLink,
    Trip,
    TripInvitation,
    TripParticipant,
)

from ..db_context import (
    create_share_token,
    final_logistics_context,
    short_date,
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


def _approved_itinerary(trip):
    if trip.final_destination_id is None:
        return None
    itinerary = Itinerary.objects.filter(
        destination_id=trip.final_destination_id,
        approved_at__isnull=False,
    ).first()
    if itinerary is None or not itinerary.items.exists():
        return None
    return itinerary


def _active_share_link(trip):
    return (
        ReadOnlyShareLink.objects.filter(trip=trip, revoked_at__isnull=True)
        .filter(Q(expires_at__isnull=True) | Q(expires_at__gt=timezone.now()))
        .order_by('-created_at')
        .first()
    )


def _shared_itinerary(trip, itinerary):
    entries_by_day = {}
    for item in itinerary.items.select_related('activity').order_by('start_at', 'position'):
        start = timezone.localtime(item.start_at)
        entries_by_day.setdefault(start.date(), []).append({
            'time': start.strftime('%H:%M'),
            'title': item.activity.name,
            'place': item.activity.description,
            'icon': 'pin',
        })

    days = [
        {
            'title': day.strftime('%A, %B ') + str(day.day),
            'note': f'{len(entries)} plans',
            'entries': entries,
        }
        for day, entries in sorted(entries_by_day.items())
    ]
    return {
        'destination': trip.final_destination.city,
        'country': trip.final_destination.country,
        'dates': (
            f'{short_date(trip.departure_date)}–{trip.return_date.day}, '
            f'{trip.return_date.year}'
        ),
        'summary': f'{(trip.return_date - trip.departure_date).days} nights',
        'photo': trip.final_destination.city.lower(),
        'days': days,
        'logistics': final_logistics_context(
            trip,
            include_costs=False,
            include_descriptions=False,
        ),
        'foot': 'This read-only link shows the approved itinerary and final trip logistics.',
    }


def share_manage(request, slug):
    """Make, inspect or revoke the read-only link (FR-09, NFR-02)."""
    trip = _trip_for_member(slug, request.user)
    token = ''
    if request.method == 'POST':
        action = request.POST.get('action')
        if action == 'new_link':
            with transaction.atomic():
                trip = Trip.objects.select_for_update().get(pk=trip.pk)
                if _approved_itinerary(trip) is None:
                    messages.error(
                        request,
                        'Approve an itinerary with at least one activity before sharing it.',
                    )
                else:
                    ReadOnlyShareLink.objects.filter(
                        trip=trip,
                        revoked_at__isnull=True,
                    ).update(revoked_at=timezone.now())
                    token = create_share_token(trip, request.user)
                    messages.success(request, 'Your read-only link is ready to copy.')
        elif action == 'revoke':
            with transaction.atomic():
                trip = Trip.objects.select_for_update().get(pk=trip.pk)
                revoked = ReadOnlyShareLink.objects.filter(
                    trip=trip,
                    revoked_at__isnull=True,
                ).update(revoked_at=timezone.now())
            if revoked:
                messages.success(request, 'The read-only link has been revoked.')
            else:
                messages.info(request, 'There is no active read-only link to revoke.')
        else:
            messages.error(request, 'Choose a valid link action.')

    active_link = _active_share_link(trip)
    can_share = _approved_itinerary(trip) is not None
    link = (
        request.build_absolute_uri(
            reverse('web:share_view', args=[token]),
        )
        if token else ''
    )
    context = _shell_for_trip('itinerary', trip)
    context.update(
        {
            'nav_section': 'trips',
            'share': {
                'title': 'Share the itinerary',
                'lede': 'A read-only view for anyone with the link.',
                'token': token,
                'link': link,
                'active': active_link is not None,
                'can_share': can_share,
                'created': (
                    'Created just now' if token
                    else (
                        f'Created {timezone.localtime(active_link.created_at):%b %d, %Y}'
                        if active_link else 'No active link'
                    )
                ),
                'views': 'Active read-only link' if active_link else 'No active link',
                'shown': ['Final destination', 'Approved itinerary'],
                'hidden': ['Votes', 'Scores', 'Expenses', 'Balances', 'Costs', 'Personal details'],
                'revoke_note': (
                    'The raw token is shown only when it is created. If you leave '
                    'without copying it, replace the link to get a new one.'
                ),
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
    itinerary = _approved_itinerary(link.trip)
    if itinerary is None:
        return redirect('web:share_expired')
    return render(
        request,
        'web/sharing/share_view.html',
        {
            'shared': _shared_itinerary(link.trip, itinerary),
        },
    )


@login_not_required
def share_expired(request):
    """A revoked link shows the visitor nothing about the trip."""
    return render(request, 'web/sharing/share_expired.html', {'expired': ui.SHARE['expired']})
