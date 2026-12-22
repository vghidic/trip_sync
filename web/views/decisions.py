"""Voting on proposals, and the steps from votes to an itinerary."""

from decimal import Decimal

from django.contrib import messages
from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from trips.models import (
    AccommodationVote,
    ActivityScore,
    DestinationVote,
    ProposalStatus,
    TransferVote,
)

from ..db_context import (
    trip_context,
    user_initials,
)
from ..forms import (
    ActivityRatingForm,
    DestinationVoteForm,
    FinalTransferSelectionForm,
    PickOneVoteForm,
)
from ..proposal_kinds import (
    KINDS,
    VISIBLE_STATUSES,
    can_edit,
    delete_blocker,
    votable,
)
from .common import _segments, _shell, _shell_for_trip, _trip_for_member

# Voting page slug -> the kind of proposal it votes on.
DECISION_KINDS = {
    'destination': 'destination',
    'activities': 'activity',
    'stay': 'accommodation',
    'transfers': 'transfer',
}
# Stays and transfers: one pick per member and destination.
PICK_ONE_VOTES = {
    'accommodation': (AccommodationVote, 'accommodation'),
    'transfer': (TransferVote, 'transfer'),
}

DECISION_COPY = {
    'destination': {
        'index': 'Destination vote',
        'title': 'Choose a destination',
        'lede': 'Vote yes or no for each approved destination.',
        'note': 'Your vote is saved once per destination and can be changed while voting is open.',
    },
    'activities': {
        'index': 'Activity scores',
        'title': 'Choose activities',
        'lede': 'Score each approved activity from 1 to 5.',
        'note': 'Your score is saved once per activity and can be changed while voting is open.',
    },
    'stay': {
        'index': 'Stay vote',
        'title': 'Choose where to stay',
        'lede': 'Pick one approved stay in each destination.',
        'note': 'You back one stay per destination. Picking another in that city moves your vote.',
        'propose_label': 'Propose a stay',
    },
    'transfers': {
        'index': 'Transfer vote',
        'title': 'Choose how to get there',
        'lede': 'Pick one approved transfer in each destination.',
        'note': 'You back one transfer per destination. Picking another in that city moves your vote.',
        'propose_label': 'Propose a transfer',
    },
}


def _name(user):
    return user.get_full_name() or user.get_username()


def _save_vote(request, trip, decision_slug, kind):
    """Record the signed-in member's vote from a POST, with a message."""
    if decision_slug == 'destination':
        form = DestinationVoteForm(request.POST, trip=trip)
        if form.is_valid():
            DestinationVote.objects.update_or_create(
                destination=form.cleaned_data['destination'],
                user=request.user,
                defaults={'value': form.cleaned_data['value'] == 'yes'},
            )
            messages.success(request, 'Your destination vote has been saved.')
        else:
            messages.error(request, 'Choose an approved destination and vote yes or no.')
    elif decision_slug == 'activities':
        form = ActivityRatingForm(request.POST, trip=trip)
        if form.is_valid():
            ActivityScore.objects.update_or_create(
                activity=form.cleaned_data['activity'],
                user=request.user,
                defaults={'score': form.cleaned_data['score']},
            )
            messages.success(request, 'Your activity score has been saved.')
        else:
            messages.error(request, 'Choose an approved activity and a score from 1 to 5.')
    else:
        form = PickOneVoteForm(request.POST, trip=trip, kind=kind)
        if form.is_valid():
            vote_model, field = PICK_ONE_VOTES[kind.slug]
            option = form.cleaned_data['option']
            vote_model.objects.update_or_create(
                destination=option.destination,
                user=request.user,
                defaults={field: option, 'trip': trip},
            )
            messages.success(request, f'Your {kind.label.lower()} vote has been saved.')
        else:
            messages.error(request, f'Choose an approved {kind.label.lower()}.')


def _leading_destinations(trip):
    """R-13: the approved destinations with the most yes votes. More than one
    means a tie, which the organizer settles."""
    destinations = list(
        votable(KINDS['destination'], trip)
        .annotate(yes=Count('votes', filter=Q(votes__value=True)))
        .order_by('pk')
    )
    if not destinations:
        return []
    most = max(destination.yes for destination in destinations)
    return [destination for destination in destinations if destination.yes == most]


def _settle_destination(request, trip):
    """Once voting is closed, pick the final destination if the votes decide it."""
    if trip.final_destination_id is not None:
        return
    leaders = _leading_destinations(trip)
    if len(leaders) == 1:
        trip.final_destination = leaders[0]
        trip.save(update_fields=['final_destination', 'updated_at'])
        messages.success(
            request, f'{leaders[0].city} has the most votes and is the final destination.',
        )
    elif leaders:
        messages.info(
            request,
            'Destinations are tied on votes. Choose the final destination.',
        )


def _accommodation_leaders(trip):
    if trip.final_destination_id is None:
        return [], 0

    stays = list(
        votable(KINDS['accommodation'], trip)
        .filter(destination_id=trip.final_destination_id)
        .annotate(vote_count=Count('votes'))
        .order_by('pk')
    )
    if not stays:
        return [], 0
    most_votes = max(stay.vote_count for stay in stays)
    return (
        [stay for stay in stays if stay.vote_count == most_votes],
        sum(stay.vote_count for stay in stays),
    )


def _settle_accommodation(request, trip):
    if (
        trip.voting_closed_at is None
        or trip.final_destination_id is None
        or trip.final_accommodation_id is not None
    ):
        return

    leaders, total_votes = _accommodation_leaders(trip)
    if len(leaders) == 1 and total_votes:
        trip.final_accommodation = leaders[0]
        trip.save(update_fields=['final_accommodation', 'updated_at'])
        messages.success(
            request,
            f'{leaders[0].name} has the most stay votes and is the final accommodation.',
        )
    elif leaders:
        message = (
            'No stay votes were cast. Choose the final accommodation.'
            if not total_votes
            else 'Stay votes are tied. Choose the final accommodation.'
        )
        messages.info(request, message)


def _destination_options(trip, user, organizer_view):
    leader_ids = (
        {destination.pk for destination in _leading_destinations(trip)}
        if trip.voting_closed_at else set()
    )
    options = []
    for destination in votable(KINDS['destination'], trip).prefetch_related('votes__user'):
        votes = list(destination.votes.all())
        my_vote = next((v.value for v in votes if v.user_id == user.pk), None)
        options.append({
            'id': destination.pk,
            'name': destination.city,
            'country': destination.country,
            'blurb': destination.description,
            'yes': sum(1 for v in votes if v.value),
            'no': sum(1 for v in votes if not v.value),
            'my_vote': 'yes' if my_vote is True else 'no' if my_vote is False else None,
            'is_final': trip.final_destination_id == destination.pk,
            'is_leader': destination.pk in leader_ids,
            'ballots': [
                {'name': _name(v.user), 'value': 'Yes' if v.value else 'No'}
                for v in votes
            ] if organizer_view else [],
            'voter_ids': {v.user_id for v in votes},
        })
    return options


def _activity_options(trip, user, organizer_view):
    options = []
    activities = votable(KINDS['activity'], trip).select_related(
        'destination',
    ).prefetch_related('scores__user')
    for activity in activities:
        scores = list(activity.scores.all())
        my_score = next((s.score for s in scores if s.user_id == user.pk), None)
        mean_score = (
            Decimal(sum(s.score for s in scores)) / Decimal(len(scores))
            if scores else None
        )
        options.append({
            'id': activity.pk,
            'name': activity.name,
            'cost': f'{activity.estimated_cost} {trip.currency}',
            'duration': f'{activity.duration_minutes} min',
            'score': f'{mean_score:.1f}' if mean_score is not None else '—',
            'submitted': len(scores),
            'my_score': my_score,
            'photo': 'default',
            'destination': activity.destination.city,
            'ballots': [
                {'name': _name(s.user), 'score': s.score} for s in scores
            ] if organizer_view else [],
            'voter_ids': {s.user_id for s in scores},
        })
    return options


def _pick_one_options(trip, user, organizer_view, kind):
    options = []
    final_ids = kind.final_ids(trip)
    for proposal in votable(kind, trip).select_related(
        'destination',
    ).prefetch_related('votes__user'):
        votes = list(proposal.votes.all())
        options.append({
            'id': proposal.pk,
            'name': kind.title(proposal),
            'meta': kind.meta(proposal, trip),
            'blurb': proposal.description,
            'votes': len(votes),
            'is_mine': any(v.user_id == user.pk for v in votes),
            'is_final': proposal.pk in final_ids,
            'ballots': [_name(v.user) for v in votes] if organizer_view else [],
            'voter_ids': {v.user_id for v in votes},
        })
    return options


def decision(request, slug, decision_slug):
    if decision_slug not in DECISION_KINDS:
        raise Http404('Unknown decision')
    kind = KINDS[DECISION_KINDS[decision_slug]]

    trip = _trip_for_member(slug, request.user)
    if request.method == 'POST':
        if trip.voting_closed_at:
            messages.error(request, 'Voting is closed for this trip.')
        else:
            _save_vote(request, trip, decision_slug, kind)
        return redirect('web:decision', slug=slug, decision_slug=decision_slug)

    organizer_view = request.user.pk == trip.organizer_id
    if decision_slug == 'destination':
        options = _destination_options(trip, request.user, organizer_view)
    elif decision_slug == 'activities':
        options = _activity_options(trip, request.user, organizer_view)
    else:
        options = _pick_one_options(trip, request.user, organizer_view, kind)

    participants = list(trip.participants.all())
    voter_ids = set().union(*(option.pop('voter_ids') for option in options))
    waiting_on = [_name(p) for p in participants if p.pk not in voter_ids]
    decision_data = dict(DECISION_COPY[decision_slug])
    decision_data.update({
        'options': options,
        'owner': {
            'name': _name(trip.organizer),
            'initials': user_initials(trip.organizer),
            'role': 'Organizer',
        },
        'due': 'Closed' if trip.voting_closed_at else 'Open',
        'voted': len(voter_ids),
        'voters': len(participants),
        'waiting_on': ', '.join(waiting_on) or 'no one',
    })
    context = _shell_for_trip('decisions', trip)
    context.update({
        'nav_section': 'trips',
        'decision': decision_data,
        'kind': kind,
        'vote_progress': _segments(decision_data['voted'], decision_data['voters']),
        'score_range': [1, 2, 3, 4, 5],
        'organizer_view': organizer_view,
        'voting_closed': trip.voting_closed_at is not None,
        'can_choose_destination': (
            organizer_view
            and trip.voting_closed_at is not None
            and trip.final_destination_id is None
        ),
    })
    if decision_slug == 'stay':
        accommodation_leaders, total_stay_votes = _accommodation_leaders(trip)
        context.update({
            'can_choose_accommodation': (
                organizer_view
                and trip.voting_closed_at is not None
                and trip.final_destination_id is not None
                and trip.final_accommodation_id is None
                and bool(accommodation_leaders)
            ),
            'accommodation_leaders': accommodation_leaders,
            'accommodation_leader_ids': {
                stay.pk for stay in accommodation_leaders
            },
            'accommodation_total_votes': total_stay_votes,
        })
    elif decision_slug == 'transfers':
        transfer_form = FinalTransferSelectionForm(trip=trip)
        context.update({
            'can_manage_final_transfers': (
                organizer_view
                and trip.voting_closed_at is not None
                and trip.final_destination_id is not None
            ),
            'final_transfer_option_ids': set(
                transfer_form.fields['transfers'].queryset.values_list(
                    'pk',
                    flat=True,
                )
            ),
            'final_transfer_ids': set(
                trip.final_transfers.values_list('pk', flat=True)
            ),
        })
    template = (
        decision_slug if decision_slug in ('destination', 'activities') else 'choice'
    )
    return render(request, f'web/decisions/decision_{template}.html', context)


def styleguide(request):
    """Every component on one page, for reviewing the CSS modules on their own."""
    context = _shell()
    context.update(
        {
            'nav_section': '',
            'score_range': [1, 2, 3, 4, 5],
            'vote_progress': _segments(4, 6),
        }
    )
    return render(request, 'web/styleguide/styleguide.html', context)


SECTION_COPY = {
    'destination': ('Proposed destinations', 'Propose a destination', 'pin', 'Vote'),
    'activity': ('Proposed activities', 'Propose an activity', 'list', 'Score'),
    'accommodation': ('Proposed stays', 'Propose a stay', 'bed', 'Vote'),
    'transfer': ('Proposed transfers', 'Propose a transfer', 'train', 'Vote'),
}


def _section(trip, user, kind):
    """One column of the decisions page: every visible proposal of a kind."""
    queryset = kind.for_trip(trip).filter(
        status__in=VISIBLE_STATUSES,
    ).select_related(kind.owner_field)
    if kind.slug in ('activity', 'accommodation', 'transfer'):
        queryset = queryset.select_related('destination')
    items = []
    for proposal in queryset:
        owner = kind.owner(proposal)
        items.append({
            'pk': proposal.pk,
            'title': kind.title(proposal),
            'meta': kind.meta(proposal, trip),
            'blurb': proposal.description,
            'by': owner.get_full_name() or owner.get_username(),
            'status': proposal.status,
            'status_label': proposal.get_status_display(),
            'reason': proposal.rejection_reason,
            'is_mine': owner.pk == user.pk,
            'can_edit': can_edit(kind, trip, proposal, user),
            'can_delete': not delete_blocker(kind, trip, proposal, user),
        })
    title, propose_label, icon, vote_label = SECTION_COPY[kind.slug]
    return {
        'kind': kind,
        'title': title,
        'propose_label': propose_label,
        'icon': icon,
        'vote_label': vote_label,
        'items': items,
        'open_count': sum(1 for item in items if item['status'] == ProposalStatus.APPROVED),
    }


def decisions(request, slug):
    """Every proposal of the trip, grouped by kind, with what you can do to it."""
    trip = _trip_for_member(slug, request.user)
    sections = [_section(trip, request.user, kind) for kind in KINDS.values()]
    by_kind = {section['kind'].slug: section['items'] for section in sections}
    trip_data = trip_context(trip)
    pending_proposals = sum(
        kind.for_trip(trip).filter(status=ProposalStatus.PROPOSED).count()
        for kind in KINDS.values()
    )
    final_stays, _ = _accommodation_leaders(trip)
    has_final_transfer_options = bool(
        trip.voting_closed_at
        and trip.final_destination_id
        and votable(KINDS['transfer'], trip)
        .filter(destination_id=trip.final_destination_id)
        .exists()
    )
    context = _shell_for_trip('decisions', trip)
    context.update({
        'nav_section': 'trips',
        'sections': sections,
        'destinations': by_kind['destination'],
        'activities': by_kind['activity'],
        'accommodations': by_kind['accommodation'],
        'transfers': by_kind['transfer'],
        'pending_proposals': pending_proposals,
        'is_organizer': request.user.pk == trip.organizer_id,
        'voting_closed': trip.voting_closed_at is not None,
        'has_final_destination': trip.final_destination_id is not None,
        'can_choose_final_accommodation': (
            trip.voting_closed_at is not None
            and trip.final_destination_id is not None
            and trip.final_accommodation_id is None
            and bool(final_stays)
        ),
        'can_manage_final_transfers': has_final_transfer_options,
        'has_final_transfers': trip.final_transfers.exists(),
        'trip_progress': _segments(
            trip_data['decisions_settled'],
            trip_data['decisions_total'],
        ),
    })
    return render(request, 'web/decisions/decisions_index.html', context)


def close_vote(request, slug, decision_slug):
    """Locking a vote is irreversible (FR-18, R-10), so it gets its own screen."""
    if decision_slug not in DECISION_KINDS:
        raise Http404('Unknown decision')

    trip = _trip_for_member(slug, request.user)
    if trip.organizer_id != request.user.pk:
        raise Http404('Only the organizer can close voting.')

    if request.method == 'POST':
        if trip.voting_closed_at is None:
            trip.voting_closed_at = timezone.now()
            trip.save(update_fields=['voting_closed_at', 'updated_at'])
            messages.success(request, 'Voting is now closed for this trip.')
        else:
            messages.info(request, 'Voting was already closed for this trip.')
        _settle_destination(request, trip)
        _settle_accommodation(request, trip)
        return redirect('web:decisions', slug=slug)

    approved = ProposalStatus.APPROVED
    voter_ids = set(DestinationVote.objects.filter(
        destination__trip=trip, destination__status=approved,
    ).values_list('user_id', flat=True))
    voter_ids |= set(ActivityScore.objects.filter(
        activity__destination__trip=trip, activity__status=approved,
    ).values_list('user_id', flat=True))
    voter_ids |= set(AccommodationVote.objects.filter(
        destination__trip=trip, accommodation__status=approved,
    ).values_list('user_id', flat=True))
    voter_ids |= set(TransferVote.objects.filter(
        destination__trip=trip, transfer__status=approved,
    ).values_list('user_id', flat=True))
    participants = list(trip.participants.all())
    waiting_on = [_name(p) for p in participants if p.pk not in voter_ids]
    close = {
        'title': 'Close voting for this trip',
        'lede': (
            'This closes voting on destinations, activities, stays and transfers. '
            'Saved votes remain visible.'
        ),
        'voted': len(voter_ids),
        'voters': len(participants),
        'outstanding': waiting_on,
        'due': 'Closed' if trip.voting_closed_at else 'Open',
        'effects': [
            'No one can submit or change a vote after closure.',
            'Proposals can no longer be added, edited, deleted or reviewed.',
            'The organizer can still review all individual votes.',
        ],
    }
    context = _shell_for_trip('decisions', trip)
    context.update({
        'nav_section': 'trips',
        'close': close,
        'vote_progress': _segments(close['voted'], close['voters']),
        'voting_closed': trip.voting_closed_at is not None,
    })
    return render(request, 'web/decisions/close_vote.html', context)


@require_POST
def choose_destination(request, slug):
    """R-13: the organizer picks the final destination among the tied leaders."""
    trip = _trip_for_member(slug, request.user)
    if trip.organizer_id != request.user.pk:
        raise Http404('Only the organizer can choose the final destination.')
    decision_url = redirect('web:decision', slug=slug, decision_slug='destination')
    if trip.voting_closed_at is None:
        messages.error(request, 'Close voting before choosing the final destination.')
        return decision_url
    if trip.final_destination_id is not None:
        messages.info(request, 'The final destination has already been chosen.')
        return decision_url

    pk = request.POST.get('destination', '')
    if not pk.isdigit():
        raise Http404('Unknown destination')
    destination = get_object_or_404(votable(KINDS['destination'], trip), pk=pk)
    if destination not in _leading_destinations(trip):
        messages.error(
            request, 'Only a destination with the most votes can be chosen.',
        )
        return decision_url

    trip.final_destination = destination
    trip.save(update_fields=['final_destination', 'updated_at'])
    _settle_accommodation(request, trip)
    messages.success(
        request,
        f'{destination.city} is the final destination. You can build the itinerary now.',
    )
    return redirect('planner:itinerary', slug=slug)


@require_POST
def choose_accommodation(request, slug):
    trip = _trip_for_member(slug, request.user)
    decision_url = redirect(
        'web:decision',
        slug=slug,
        decision_slug='stay',
    )
    if trip.organizer_id != request.user.pk:
        raise Http404('Only the organizer can choose the final accommodation.')
    if trip.voting_closed_at is None:
        messages.error(request, 'Close voting before choosing the final accommodation.')
        return decision_url
    if trip.final_accommodation_id is not None:
        messages.info(request, 'The final accommodation has already been chosen.')
        return decision_url

    leaders, _ = _accommodation_leaders(trip)
    pk = request.POST.get('accommodation', '')
    if not pk.isdigit():
        raise Http404('Unknown accommodation')
    accommodation = next((stay for stay in leaders if stay.pk == int(pk)), None)
    if accommodation is None:
        messages.error(
            request,
            'Choose one of the most-voted stays, or an approved stay when there are no votes.',
        )
        return decision_url

    trip.final_accommodation = accommodation
    trip.save(update_fields=['final_accommodation', 'updated_at'])
    messages.success(request, f'{accommodation.name} is the final accommodation.')
    return decision_url


@require_POST
def set_final_transfers(request, slug):
    trip = _trip_for_member(slug, request.user)
    decision_url = redirect(
        'web:decision',
        slug=slug,
        decision_slug='transfers',
    )
    if trip.organizer_id != request.user.pk:
        raise Http404('Only the organizer can choose final transfers.')
    if trip.voting_closed_at is None:
        messages.error(request, 'Close voting before choosing final transfers.')
        return decision_url
    if trip.final_destination_id is None:
        messages.error(request, 'Choose the final destination before final transfers.')
        return decision_url

    form = FinalTransferSelectionForm(request.POST, trip=trip)
    if not form.is_valid():
        messages.error(request, 'Choose only approved transfers for the final destination.')
        return decision_url

    trip.final_transfers.set(form.cleaned_data['transfers'])
    messages.success(request, 'Final transfers have been updated.')
    return decision_url


def itinerary_build(request, slug):
    """Superseded by the planner's itinerary window, which generates, explains
    and approves the itinerary (FR-20, FR-22, FR-25). Kept so old links work."""
    return redirect('planner:itinerary', slug=slug)
