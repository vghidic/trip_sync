"""A proposal's life: suggested, fixed or withdrawn by its author, then
approved or rejected by the organizer (FR-10 .. FR-13)."""

from django.contrib import messages
from django.http import Http404
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from trips.models import ProposalStatus

from ..db_context import short_date
from ..forms import PROPOSAL_FORMS, ProposalReviewForm
from ..proposal_kinds import KINDS, can_edit, delete_blocker, kind_for, remove
from .common import _shell_for_trip, _trip_for_member

PROPOSE_COPY = {
    'destination': {
        'title': 'Propose a destination',
        'edit_title': 'Edit your destination',
        'crumb': 'Destination',
        'lede': 'Suggest a place for the group to consider.',
        'submit': 'Propose destination',
        'next_steps': [
            'The organizer approves or rejects it.',
            'Once approved, everyone votes yes or no.',
        ],
    },
    'activity': {
        'title': 'Propose an activity',
        'edit_title': 'Edit your activity',
        'crumb': 'Activity',
        'lede': 'Suggest something to do at any destination under consideration.',
        'submit': 'Propose activity',
        'next_steps': [
            'The organizer approves or rejects it.',
            'Once approved, everyone scores it from 1 to 5.',
        ],
    },
    'accommodation': {
        'title': 'Propose a stay',
        'edit_title': 'Edit your stay',
        'crumb': 'Stay',
        'lede': 'Suggest somewhere for the group to sleep.',
        'submit': 'Propose stay',
        'next_steps': [
            'The organizer approves or rejects it.',
            'Once approved, everyone picks one preferred stay per destination.',
        ],
    },
    'transfer': {
        'title': 'Propose a transfer',
        'edit_title': 'Edit your transfer',
        'crumb': 'Transfer',
        'lede': 'Suggest how the group gets from A to B.',
        'submit': 'Propose transfer',
        'next_steps': [
            'The organizer approves or rejects it.',
            'Once approved, everyone picks one preferred transfer per destination.',
        ],
    },
}


def _form_page(request, trip, kind, form, copy):
    context = _shell_for_trip('decisions', trip)
    context.update({
        'nav_section': 'trips',
        'propose': copy,
        'form': form,
        'voting_closed': trip.voting_closed_at is not None,
        'has_destinations': (
            form.fields['destination'].queryset.exists()
            if 'destination' in form.fields
            else True
        ),
    })
    return render(request, f'web/decisions/propose_{kind.slug}.html', context)


def propose(request, slug, kind):
    """Suggest a destination, activity, stay or transfer to the group."""
    kind = kind_for(kind)
    trip = _trip_for_member(slug, request.user)
    if request.method == 'POST' and trip.voting_closed_at:
        messages.error(request, 'Proposals are closed for this trip.')
        return redirect('web:decisions', slug=slug)

    form = PROPOSAL_FORMS[kind.slug](
        request.POST if request.method == 'POST' else None,
        trip=trip,
        proposed_by=request.user,
    )
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(
            request, 'Your proposal has been saved. The organizer will review it.',
        )
        return redirect('web:decisions', slug=slug)

    copy = dict(PROPOSE_COPY[kind.slug], eyebrow='For the trip')
    return _form_page(request, trip, kind, form, copy)


def proposal_edit(request, slug, kind, pk):
    """Fix your own proposal before it is approved (SCRUM-16)."""
    kind = kind_for(kind)
    trip = _trip_for_member(slug, request.user)
    proposal = kind.get(trip, pk)
    if not can_edit(kind, trip, proposal, request.user):
        if kind.owner_id(proposal) != request.user.pk:
            raise Http404('Only the author can edit a proposal.')
        messages.error(
            request,
            'This proposal can no longer be edited: it has been approved, '
            'or voting is closed.',
        )
        return redirect('web:decisions', slug=slug)

    was_rejected = proposal.status == ProposalStatus.REJECTED
    form = PROPOSAL_FORMS[kind.slug](
        request.POST if request.method == 'POST' else None,
        instance=proposal,
        trip=trip,
        proposed_by=request.user,
    )
    if request.method == 'POST' and form.is_valid():
        proposal = form.save(commit=False)
        if was_rejected:
            # Fixed after a rejection: back in the organizer's queue.
            proposal.status = ProposalStatus.PROPOSED
            proposal.rejection_reason = ''
        proposal.save()
        messages.success(
            request,
            'Your changes are saved and the proposal is back in review.'
            if was_rejected else 'Your changes are saved.',
        )
        return redirect('web:decisions', slug=slug)

    copy = dict(
        PROPOSE_COPY[kind.slug],
        title=PROPOSE_COPY[kind.slug]['edit_title'],
        eyebrow='Your proposal',
        lede=(
            f'Rejected: “{proposal.rejection_reason}”. Saving sends it back to the organizer.'
            if was_rejected else 'Fix anything before the organizer reviews it.'
        ),
        submit='Save changes',
    )
    return _form_page(request, trip, kind, form, copy)


def proposal_delete(request, slug, kind, pk):
    """Withdraw your own proposal; its votes go with it (SCRUM-16)."""
    kind = kind_for(kind)
    trip = _trip_for_member(slug, request.user)
    proposal = kind.get(trip, pk)
    if kind.owner_id(proposal) != request.user.pk:
        raise Http404('Only the author can delete a proposal.')

    blocker = delete_blocker(kind, trip, proposal, request.user)
    if blocker:
        messages.error(request, blocker)
        return redirect('web:decisions', slug=slug)

    if request.method == 'POST':
        remove(kind, proposal)
        messages.success(request, f'“{kind.title(proposal)}” has been deleted.')
        return redirect('web:decisions', slug=slug)

    vote_count = kind.votes(proposal).count()
    own_dependent_proposals = 0
    if kind.slug == 'destination':
        own_dependent_proposals = sum(
            queryset.filter(proposed_by=request.user)
            .exclude(status=ProposalStatus.REMOVED)
            .count()
            for queryset in (
                proposal.activity_proposals,
                proposal.accommodation_proposals,
                proposal.transfer_proposals,
            )
        )
    context = _shell_for_trip('decisions', trip)
    context.update({
        'nav_section': 'trips',
        'kind': kind,
        'proposal': proposal,
        'proposal_title': kind.title(proposal),
        'proposal_meta': kind.meta(proposal, trip),
        'vote_count': vote_count,
        'own_dependent_proposals': own_dependent_proposals,
    })
    return render(request, 'web/decisions/proposal_delete.html', context)


def proposals(request, slug):
    """The organizer's queue: approve or reject what the group suggested."""
    trip = _trip_for_member(slug, request.user)
    if trip.organizer_id != request.user.pk:
        raise Http404('Only the organizer can review proposals.')

    entries = []
    for kind in KINDS.values():
        queryset = kind.for_trip(trip).exclude(
            status=ProposalStatus.REMOVED,
        ).select_related(kind.owner_field)
        if kind.slug == 'activity':
            queryset = queryset.select_related('destination')
        for proposal in queryset:
            owner = kind.owner(proposal)
            entries.append((proposal.created_at, {
                'kind_slug': kind.slug,
                'kind': kind.label,
                'pk': proposal.pk,
                'state': proposal.status,
                'name': kind.title(proposal),
                'meta': f'{kind.label} · {kind.meta(proposal, trip)}',
                'blurb': proposal.description,
                'by': owner.get_full_name() or owner.get_username(),
                'when': short_date(proposal.created_at.date()),
                'note': proposal.get_status_display(),
                'reason': proposal.rejection_reason,
            }))
    entries.sort(key=lambda entry: entry[0], reverse=True)
    pending = [item for _, item in entries if item['state'] == ProposalStatus.PROPOSED]
    decided = [item for _, item in entries if item['state'] != ProposalStatus.PROPOSED]

    context = _shell_for_trip('decisions', trip)
    context.update({
        'nav_section': 'trips',
        'proposals': {'pending': pending, 'decided': decided},
        'voting_closed': trip.voting_closed_at is not None,
    })
    return render(request, 'web/decisions/proposals.html', context)


@require_POST
def proposal_review(request, slug, kind, pk):
    """Approve or reject one proposal; only approved ones can be voted on."""
    kind = kind_for(kind)
    trip = _trip_for_member(slug, request.user)
    if trip.organizer_id != request.user.pk:
        raise Http404('Only the organizer can review proposals.')
    proposal = kind.get(trip, pk)

    if trip.voting_closed_at is not None:
        messages.error(request, 'Voting is closed, so proposals can no longer be reviewed.')
    elif proposal.status != ProposalStatus.PROPOSED:
        messages.info(request, 'This proposal has already been reviewed.')
    else:
        form = ProposalReviewForm(request.POST)
        if not form.is_valid():
            for errors in form.errors.values():
                for error in errors:
                    messages.error(request, error)
        elif form.cleaned_data['decision'] == 'approve':
            proposal.status = ProposalStatus.APPROVED
            proposal.rejection_reason = ''
            proposal.save(update_fields=['status', 'rejection_reason', 'updated_at'])
            messages.success(
                request, f'“{kind.title(proposal)}” is approved and open for voting.',
            )
        else:
            proposal.status = ProposalStatus.REJECTED
            proposal.rejection_reason = form.cleaned_data['reason']
            proposal.save(update_fields=['status', 'rejection_reason', 'updated_at'])
            messages.success(request, f'“{kind.title(proposal)}” is rejected.')
    return redirect('web:proposals', slug=slug)
