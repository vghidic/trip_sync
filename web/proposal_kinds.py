"""The four kinds of proposal a trip collects, described in one place.

Destinations, activities, stays and transfers live in different models with
slightly different field names. Editing, removing and reviewing work the same
way for all of them (FR-12, FR-13), so the views go through `ProposalKind`
instead of branching on the model.
"""

from dataclasses import dataclass

from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone

from trips.models import (
    AccommodationProposal,
    ActivityProposal,
    Destination,
    ProposalStatus,
    TransferProposal,
)

# Proposals people can still see on the decisions page. Removed ones are gone.
VISIBLE_STATUSES = [
    ProposalStatus.PROPOSED,
    ProposalStatus.APPROVED,
    ProposalStatus.REJECTED,
]
# A proposal can be fixed by its author until the organizer approves it. A
# rejected one goes back to review once it is edited.
EDITABLE_STATUSES = [ProposalStatus.PROPOSED, ProposalStatus.REJECTED]


@dataclass(frozen=True)
class ProposalKind:
    slug: str            # as it appears in URLs
    label: str           # "Destination"
    plural: str          # "destinations"
    model: type
    owner_field: str     # who proposed it
    trip_lookup: str     # how the model reaches its trip
    votes_attr: str      # reverse accessor for its votes or scores
    decision_slug: str   # the voting page for this kind
    final_field: str = ''  # Trip field that may point at a chosen proposal
    final_many: bool = False

    def for_trip(self, trip):
        return self.model.objects.filter(**{self.trip_lookup: trip})

    def get(self, trip, pk):
        return get_object_or_404(self.for_trip(trip), pk=pk)

    def owner(self, proposal):
        return getattr(proposal, self.owner_field)

    def owner_id(self, proposal):
        return getattr(proposal, f'{self.owner_field}_id')

    def title(self, proposal):
        return proposal.city if self.model is Destination else proposal.name

    def votes(self, proposal):
        return getattr(proposal, self.votes_attr)

    def is_final(self, trip, proposal):
        return proposal.pk in self.final_ids(trip)

    def final_ids(self, trip):
        if not self.final_field:
            return set()
        if self.final_many:
            return set(getattr(trip, self.final_field).values_list('pk', flat=True))
        final_id = getattr(trip, f'{self.final_field}_id')
        return {final_id} if final_id is not None else set()

    def meta(self, proposal, trip):
        """One line of facts under the title."""
        cost = getattr(proposal, 'estimated_cost', None)
        money = f'{cost} {trip.currency}' if cost is not None else ''
        if self.model is Destination:
            parts = [proposal.country]
        elif self.model is ActivityProposal:
            parts = [
                proposal.destination.city,
                money,
                f'{proposal.duration_minutes} min',
                f'{timezone.localtime(proposal.start_at):%b %d, %H:%M}',
            ]
        elif self.model is AccommodationProposal:
            parts = [
                proposal.destination.city if proposal.destination_id else 'Destination pending',
                proposal.address,
                money,
            ]
        else:
            duration = (
                f'{proposal.duration_minutes} min' if proposal.duration_minutes else ''
            )
            parts = [
                proposal.destination.city if proposal.destination_id else 'Destination pending',
                proposal.route,
                money,
                duration,
            ]
        return ' · '.join(part for part in parts if part)


KINDS = {
    kind.slug: kind
    for kind in [
        ProposalKind(
            slug='destination',
            label='Destination',
            plural='destinations',
            model=Destination,
            owner_field='created_by',
            trip_lookup='trip',
            votes_attr='votes',
            decision_slug='destination',
            final_field='final_destination',
        ),
        ProposalKind(
            slug='activity',
            label='Activity',
            plural='activities',
            model=ActivityProposal,
            owner_field='proposed_by',
            trip_lookup='destination__trip',
            votes_attr='scores',
            decision_slug='activities',
        ),
        ProposalKind(
            slug='accommodation',
            label='Stay',
            plural='stays',
            model=AccommodationProposal,
            owner_field='proposed_by',
            trip_lookup='trip',
            votes_attr='votes',
            decision_slug='stay',
            final_field='final_accommodation',
        ),
        ProposalKind(
            slug='transfer',
            label='Transfer',
            plural='transfers',
            model=TransferProposal,
            owner_field='proposed_by',
            trip_lookup='trip',
            votes_attr='votes',
            decision_slug='transfers',
            final_field='final_transfers',
            final_many=True,
        ),
    ]
}


def kind_for(slug):
    try:
        return KINDS[slug]
    except KeyError:
        raise Http404('Unknown proposal kind')


def votable(kind, trip):
    """Only approved proposals can be voted on (SCRUM-18, SCRUM-19).

    Activities, stays and transfers need an active destination.
    """
    queryset = kind.for_trip(trip).filter(status=ProposalStatus.APPROVED)
    if kind.model in (ActivityProposal, AccommodationProposal, TransferProposal):
        queryset = queryset.filter(
            destination__status__in=[ProposalStatus.PROPOSED, ProposalStatus.APPROVED],
        )
    return queryset


def can_edit(kind, trip, proposal, user):
    return (
        trip.voting_closed_at is None
        and kind.owner_id(proposal) == user.pk
        and proposal.status in EDITABLE_STATUSES
    )


def delete_blocker(kind, trip, proposal, user):
    """Why the user can't remove this proposal, or '' if they can."""
    if kind.owner_id(proposal) != user.pk:
        return 'You can only delete your own proposals.'
    if trip.voting_closed_at is not None:
        return 'Voting is closed, so proposals can no longer be deleted.'
    if proposal.status == ProposalStatus.REMOVED:
        return 'This proposal has already been deleted.'
    if kind.is_final(trip, proposal):
        return 'This proposal was chosen for the trip and can’t be deleted.'
    if kind.model is Destination:
        dependent = (
            proposal.activity_proposals,
            proposal.accommodation_proposals,
            proposal.transfer_proposals,
        )
        if any(
            queryset.exclude(proposed_by=user)
            .exclude(status=ProposalStatus.REMOVED)
            .exists()
            for queryset in dependent
        ):
            return (
                'Other people have proposed activities, stays or transfers '
                'for this destination, so it can’t be deleted.'
            )
    return ''


@transaction.atomic
def remove(kind, proposal):
    """Delete a proposal together with its votes.

    The row is kept with the REMOVED status so the trip's history stays
    intact; it no longer shows up anywhere. A destination takes its author's
    own activities, stays and transfers with it (delete_blocker refuses anyone
    else's).
    """
    if kind.model is Destination:
        for child_kind in (
            KINDS['activity'],
            KINDS['accommodation'],
            KINDS['transfer'],
        ):
            for child in child_kind.for_trip(
                proposal.trip,
            ).filter(destination=proposal).exclude(status=ProposalStatus.REMOVED):
                if child_kind.owner_id(child) == kind.owner_id(proposal):
                    remove(child_kind, child)
    kind.votes(proposal).all().delete()
    proposal.status = ProposalStatus.REMOVED
    proposal.save(update_fields=['status', 'updated_at'])
