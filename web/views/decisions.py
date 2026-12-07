"""Trip decision, proposal, and itinerary-building views."""

from decimal import Decimal

from django.contrib import messages
from django.http import Http404
from django.shortcuts import redirect, render
from django.utils import timezone

from trips.itinerary_builder import ItineraryBuildError, build_itinerary
from trips.models import (
    ActivityProposal,
    ActivityScore,
    DestinationVote,
    Itinerary,
    ProposalStatus,
)

from ..db_context import (
    build_context,
    constraints_context,
    short_date,
    trip_context,
    user_initials,
)
from ..forms import (
    ActivityProposalForm,
    ActivityRatingForm,
    DestinationProposalForm,
    DestinationVoteForm,
    ItineraryConstraintsForm,
)
from .common import _segments, _shell, _shell_for_trip, _trip_for_member


def decision(request, slug, decision_slug):
    if decision_slug not in ('destination', 'activities'):
        raise Http404('Unknown decision')

    trip = _trip_for_member(slug, request.user)
    if request.method == 'POST':
        if trip.voting_closed_at:
            messages.error(request, 'Voting is closed for this trip.')
            return redirect(
                'web:decision',
                slug=slug,
                decision_slug=decision_slug,
            )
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
                messages.error(request, 'Choose a destination and vote yes or no.')
        else:
            form = ActivityRatingForm(request.POST, trip=trip)
            if form.is_valid():
                ActivityScore.objects.update_or_create(
                    activity=form.cleaned_data['activity'],
                    user=request.user,
                    defaults={'score': form.cleaned_data['score']},
                )
                messages.success(request, 'Your activity score has been saved.')
            else:
                messages.error(request, 'Choose an activity and a score from 1 to 5.')
        return redirect(
            'web:decision',
            slug=slug,
            decision_slug=decision_slug,
        )

    participants = list(trip.participants.all())
    participant_names = {
        participant.pk: (participant.get_full_name() or participant.get_username())
        for participant in participants
    }
    organizer_view = request.user.pk == trip.organizer_id
    voter_ids = set()
    options = []
    if decision_slug == 'destination':
        destinations = trip.destinations.filter(
            status__in=[ProposalStatus.PROPOSED, ProposalStatus.APPROVED],
        ).prefetch_related('votes__user')
        for destination in destinations:
            votes = list(destination.votes.all())
            voter_ids.update(vote.user_id for vote in votes)
            yes_votes = [vote for vote in votes if vote.value]
            no_votes = [vote for vote in votes if not vote.value]
            my_vote = next(
                (vote.value for vote in votes if vote.user_id == request.user.pk),
                None,
            )
            options.append(
                {
                    'id': destination.pk,
                    'name': destination.city,
                    'country': destination.country,
                    'blurb': destination.description,
                    'yes': len(yes_votes),
                    'no': len(no_votes),
                    'my_vote': (
                        'yes' if my_vote is True else 'no' if my_vote is False else None
                    ),
                    'ballots': [
                        {
                            'name': (
                                vote.user.get_full_name() or vote.user.get_username()
                            ),
                            'value': 'Yes' if vote.value else 'No',
                        }
                        for vote in votes
                    ]
                    if organizer_view
                    else [],
                }
            )
        decision_data = {
            'index': 'Destination vote',
            'title': 'Choose a destination',
            'lede': 'Vote yes or no for each destination under consideration.',
            'note': 'Your vote is saved once per destination and can be changed while voting is open.',
        }
    else:
        activities = (
            ActivityProposal.objects.filter(
                destination__trip=trip,
                status__in=[ProposalStatus.PROPOSED, ProposalStatus.APPROVED],
            )
            .select_related('destination')
            .prefetch_related('scores__user')
        )
        for activity in activities:
            scores = list(activity.scores.all())
            voter_ids.update(score.user_id for score in scores)
            my_score = next(
                (score.score for score in scores if score.user_id == request.user.pk),
                None,
            )
            mean_score = (
                Decimal(sum(score.score for score in scores)) / Decimal(len(scores))
                if scores
                else None
            )
            options.append(
                {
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
                        {
                            'name': (
                                score.user.get_full_name() or score.user.get_username()
                            ),
                            'score': score.score,
                        }
                        for score in scores
                    ]
                    if organizer_view
                    else [],
                }
            )
        decision_data = {
            'index': 'Activity scores',
            'title': 'Choose activities',
            'lede': 'Score each activity from 1 to 5.',
            'note': 'Your score is saved once per activity and can be changed while voting is open.',
        }

    waiting_on = [
        participant_names[participant.pk]
        for participant in participants
        if participant.pk not in voter_ids
    ]
    decision_data.update(
        {
            'options': options,
            'owner': {
                'name': trip.organizer.get_full_name() or trip.organizer.get_username(),
                'initials': user_initials(trip.organizer),
                'role': 'Organizer',
            },
            'due': 'Closed' if trip.voting_closed_at else 'Open',
            'voted': len(voter_ids),
            'voters': len(participants),
            'waiting_on': ', '.join(waiting_on) or 'no one',
        }
    )
    context = _shell_for_trip('decisions', trip)
    context.update(
        {
            'nav_section': 'trips',
            'decision': decision_data,
            'vote_progress': _segments(
                decision_data['voted'],
                decision_data['voters'],
            ),
            'score_range': [1, 2, 3, 4, 5],
            'organizer_view': organizer_view,
            'voting_closed': trip.voting_closed_at is not None,
        }
    )
    return render(request, 'web/decisions/decision_%s.html' % decision_slug, context)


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


def decisions(request, slug):
    """Every decision between here and an itinerary, in order."""
    trip = _trip_for_member(slug, request.user)
    destinations = list(
        trip.destinations.filter(
            status__in=[ProposalStatus.PROPOSED, ProposalStatus.APPROVED],
        ).select_related('created_by')
    )
    activities = list(
        ActivityProposal.objects.filter(
            destination__trip=trip,
            status__in=[ProposalStatus.PROPOSED, ProposalStatus.APPROVED],
        ).select_related('destination', 'proposed_by')
    )
    trip_data = trip_context(trip)
    pending_proposals = (
        trip.destinations.filter(status=ProposalStatus.PROPOSED).count()
        + ActivityProposal.objects.filter(
            destination__trip=trip,
            status=ProposalStatus.PROPOSED,
        ).count()
    )
    context = _shell_for_trip('decisions', trip)
    context.update(
        {
            'nav_section': 'trips',
            'destinations': destinations,
            'activities': activities,
            'pending_proposals': pending_proposals,
            'is_organizer': request.user.pk == trip.organizer_id,
            'trip_progress': _segments(
                trip_data['decisions_settled'],
                trip_data['decisions_total'],
            ),
        }
    )
    return render(request, 'web/decisions/decisions_index.html', context)


def propose(request, slug, kind):
    """Suggest a destination or an activity to the group (FR-10, FR-11)."""
    proposal_forms = {
        'destination': DestinationProposalForm,
        'activity': ActivityProposalForm,
    }
    proposal_copy = {
        'destination': {
            'title': 'Propose a destination',
            'crumb': 'Destination',
            'eyebrow': 'For the trip',
            'lede': 'Suggest a place for the group to consider.',
            'submit': 'Propose destination',
            'next_steps': ['The destination is saved for the group to review.'],
        },
        'activity': {
            'title': 'Propose an activity',
            'crumb': 'Activity',
            'eyebrow': 'For the trip',
            'lede': 'Suggest something to do at any destination under consideration.',
            'submit': 'Propose activity',
            'next_steps': ['The activity is saved under the selected destination.'],
        },
    }
    if kind not in proposal_forms:
        raise Http404('Unknown proposal kind')

    trip = _trip_for_member(slug, request.user)
    if request.method == 'POST' and trip.voting_closed_at:
        messages.error(request, 'Proposals are closed for this trip.')
        return redirect('web:decisions', slug=slug)

    form_class = proposal_forms[kind]
    form = form_class(
        request.POST if request.method == 'POST' else None,
        trip=trip,
        proposed_by=request.user,
    )
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'Your proposal has been saved.')
        return redirect('web:decisions', slug=slug)

    context = _shell_for_trip('decisions', trip)
    context.update(
        {
            'nav_section': 'trips',
            'propose': proposal_copy[kind],
            'form': form,
            'voting_closed': trip.voting_closed_at is not None,
            'has_destinations': (
                form.fields['destination'].queryset.exists()
                if kind == 'activity'
                else True
            ),
        }
    )
    return render(request, 'web/decisions/propose_%s.html' % kind, context)


def proposals(request, slug):
    """The organizer's read-only list of proposals awaiting review."""
    trip = _trip_for_member(slug, request.user)
    if trip.organizer_id != request.user.pk:
        raise Http404('Only the organizer can review proposals.')

    entries = []
    for destination in trip.destinations.select_related('created_by'):
        entries.append(
            (
                destination.created_at,
                {
                    'state': destination.status,
                    'name': destination.city,
                    'meta': f'Destination · {destination.country}',
                    'blurb': destination.description,
                    'by': destination.created_by.get_full_name()
                    or destination.created_by.get_username(),
                    'when': short_date(destination.created_at.date()),
                    'kind': 'Destination',
                    'note': destination.get_status_display(),
                },
            )
        )
    for activity in ActivityProposal.objects.filter(
        destination__trip=trip,
    ).select_related('destination', 'proposed_by'):
        entries.append(
            (
                activity.created_at,
                {
                    'state': activity.status,
                    'name': activity.name,
                    'meta': (
                        f'{activity.destination.city} · {activity.estimated_cost} '
                        f'{trip.currency} · {activity.duration_minutes} min · '
                        f'{timezone.localtime(activity.start_at):%b %d %H:%M}'
                    ),
                    'blurb': activity.description,
                    'by': activity.proposed_by.get_full_name()
                    or activity.proposed_by.get_username(),
                    'when': short_date(activity.created_at.date()),
                    'kind': 'Activity',
                    'note': activity.get_status_display(),
                },
            )
        )
    entries.sort(key=lambda entry: entry[0], reverse=True)
    pending = [item for _, item in entries if item['state'] == ProposalStatus.PROPOSED]
    decided = [item for _, item in entries if item['state'] != ProposalStatus.PROPOSED]

    context = _shell_for_trip('decisions', trip)
    context.update(
        {
            'nav_section': 'trips',
            'proposals': {'pending': pending, 'decided': decided},
        }
    )
    return render(request, 'web/decisions/proposals.html', context)


def close_vote(request, slug, decision_slug):
    """Locking a vote is irreversible (FR-18, R-10), so it gets its own screen."""
    if decision_slug not in ('destination', 'activities'):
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
        return redirect('web:decisions', slug=slug)

    destination_voters = set(
        DestinationVote.objects.filter(
            destination__trip=trip,
            destination__status__in=[
                ProposalStatus.PROPOSED,
                ProposalStatus.APPROVED,
            ],
        ).values_list('user_id', flat=True)
    )
    activity_voters = set(
        ActivityScore.objects.filter(
            activity__destination__trip=trip,
            activity__status__in=[
                ProposalStatus.PROPOSED,
                ProposalStatus.APPROVED,
            ],
        ).values_list('user_id', flat=True)
    )
    voter_ids = destination_voters | activity_voters
    participants = list(trip.participants.all())
    waiting_on = [
        participant.get_full_name() or participant.get_username()
        for participant in participants
        if participant.pk not in voter_ids
    ]
    close = {
        'title': 'Close voting for this trip',
        'lede': 'This closes voting on destinations and activities. Saved votes remain visible.',
        'voted': len(voter_ids),
        'voters': len(participants),
        'outstanding': waiting_on,
        'due': 'Closed' if trip.voting_closed_at else 'Open',
        'effects': [
            'No one can submit or change a vote after closure.',
            'The organizer can still review all individual votes.',
        ],
    }
    context = _shell_for_trip('decisions', trip)
    context.update(
        {
            'nav_section': 'trips',
            'close': close,
            'vote_progress': _segments(close['voted'], close['voters']),
            'voting_closed': trip.voting_closed_at is not None,
        }
    )
    return render(request, 'web/decisions/close_vote.html', context)


def constraints(request, slug):
    """What the build has to respect, and the button that runs it (FR-20, FR-21)."""
    trip = _trip_for_member(slug, request.user)
    if trip.organizer_id != request.user.pk:
        raise Http404('Only the organizer can build the itinerary.')
    if not trip.final_destination_id:
        messages.info(request, 'Choose the final destination before building the itinerary.')
        return redirect('web:decisions', slug=slug)

    form = ItineraryConstraintsForm(
        request.POST if request.method == 'POST' else None,
        trip=trip,
    )
    if request.method == 'POST' and form.is_valid():
        form.save(request.user)
        try:
            build_itinerary(trip)
        except ItineraryBuildError as error:
            # The constraints stay saved, so the page shows what to change.
            messages.error(request, str(error))
            return redirect('web:constraints', slug=slug)
        messages.success(request, 'The itinerary is built. Here is why each activity is in or out.')
        return redirect('web:itinerary_build', slug=slug)

    context = _shell_for_trip('decisions', trip)
    context.update(
        {
            'nav_section': 'trips',
            'form': form,
            'constraints': constraints_context(trip, form),
        }
    )
    return render(request, 'web/planning/constraints.html', context)


def itinerary_build(request, slug):
    """The built itinerary, with a reason per activity (FR-20, FR-22, FR-25)."""
    trip = _trip_for_member(slug, request.user)
    is_organizer = trip.organizer_id == request.user.pk
    if request.method == 'POST':
        if not is_organizer:
            raise Http404('Only the organizer can approve the itinerary.')
        itinerary = Itinerary.objects.filter(
            destination_id=trip.final_destination_id,
        ).first()
        if itinerary is None:
            messages.error(request, 'Build the itinerary before approving it.')
            return redirect('web:itinerary_build', slug=slug)
        if itinerary.approved_at is None:
            itinerary.approved_at = timezone.now()
            itinerary.approved_by = request.user
            itinerary.save(update_fields=['approved_at', 'approved_by', 'updated_at'])
            messages.success(request, 'The itinerary is approved.')
        return redirect('web:itinerary', slug=slug)

    context = _shell_for_trip('itinerary', trip)
    context.update(
        {
            'nav_section': 'trips',
            'build': build_context(trip),
            'is_organizer': is_organizer,
        }
    )
    return render(request, 'web/planning/itinerary_build.html', context)
