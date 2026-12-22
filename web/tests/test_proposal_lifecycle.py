"""Editing, deleting and reviewing proposals, and voting on stays and transfers.

Covers SCRUM-16 (edit/delete own proposal), SCRUM-17 (approve/reject),
the approved-only rule of SCRUM-18/19, and the stay and transfer votes.
"""

from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from trips.models import (
    AccommodationProposal,
    AccommodationVote,
    ActivityProposal,
    ActivityScore,
    Destination,
    DestinationVote,
    ProposalStatus,
    TransferProposal,
    TransferVote,
    Trip,
    TripParticipant,
)


class ProposalTestCase(TestCase):
    def setUp(self):
        User = get_user_model()
        self.organizer = User.objects.create_user(
            username='ana@example.com', email='ana@example.com',
            password='a-long-secret-1', first_name='Ana',
        )
        self.member = User.objects.create_user(
            username='bogdan@example.com', email='bogdan@example.com',
            password='a-long-secret-2', first_name='Bogdan',
        )
        departure = timezone.localdate() + timedelta(days=10)
        self.trip = Trip.objects.create(
            name='Lisabona',
            organizer=self.organizer,
            departure_date=departure,
            return_date=departure + timedelta(days=3),
            budget_per_person=Decimal('500.00'),
            currency='RON',
        )
        TripParticipant.objects.get_or_create(trip=self.trip, user=self.organizer)
        TripParticipant.objects.create(trip=self.trip, user=self.member)

    def url(self, name, *args):
        return reverse(f'web:{name}', args=[self.trip.slug, *args])

    def destination(self, by, city='Porto', status=ProposalStatus.PROPOSED):
        return Destination.objects.create(
            trip=self.trip, city=city, country='Portugal', created_by=by, status=status,
        )

    def activity(self, destination, by, name='Tram ride', status=ProposalStatus.PROPOSED):
        return ActivityProposal.objects.create(
            destination=destination, proposed_by=by, name=name,
            estimated_cost=Decimal('10.00'), duration_minutes=60,
            start_at=timezone.now(), status=status,
        )

    def stay(
        self, by, name='Casa do Pátio', status=ProposalStatus.PROPOSED,
        destination=None,
    ):
        destination = destination or self.proposal_destination()
        return AccommodationProposal.objects.create(
            trip=self.trip, destination=destination, proposed_by=by, name=name,
            estimated_cost=Decimal('900.00'), status=status,
        )

    def transfer(
        self, by, name='Shared van', status=ProposalStatus.PROPOSED,
        destination=None,
    ):
        destination = destination or self.proposal_destination()
        return TransferProposal.objects.create(
            trip=self.trip, destination=destination, proposed_by=by, name=name,
            estimated_cost=Decimal('60.00'), status=status,
        )

    def proposal_destination(self):
        destination = Destination.objects.filter(
            trip=self.trip,
            status__in=[ProposalStatus.PROPOSED, ProposalStatus.APPROVED],
        ).first()
        return destination or self.destination(
            self.organizer, status=ProposalStatus.APPROVED,
        )

    def close_voting(self):
        self.trip.voting_closed_at = timezone.now()
        self.trip.save(update_fields=['voting_closed_at'])


class DecisionCountTests(ProposalTestCase):
    """Rejected and deleted proposals are out of the "Waiting on the group" count."""

    def test_rejected_and_removed_proposals_are_not_counted(self):
        self.destination(self.member, 'Lisbon', status=ProposalStatus.APPROVED)
        self.destination(self.member, 'Porto', status=ProposalStatus.REJECTED)
        self.stay(self.member, status=ProposalStatus.APPROVED)
        self.stay(self.member, 'Hostel', status=ProposalStatus.REJECTED)
        self.transfer(self.member, status=ProposalStatus.REMOVED)
        self.client.force_login(self.organizer)

        response = self.client.get(self.url('decisions'))

        # Lisbon and the approved stay, out of those two plus the final destination.
        self.assertContains(response, '2 of 3 settled')


class EditProposalTests(ProposalTestCase):
    """SCRUM-16: I can edit only my own proposals, while voting is open."""

    def test_author_can_assign_a_destination_to_a_legacy_unassigned_stay(self):
        destination = self.proposal_destination()
        stay = AccommodationProposal.objects.create(
            trip=self.trip,
            proposed_by=self.member,
            name='Old stay',
            estimated_cost=Decimal('700.00'),
        )
        self.client.force_login(self.member)

        response = self.client.post(
            self.url('proposal_edit', 'accommodation', stay.pk),
            {
                'destination': destination.pk,
                'name': 'Old stay',
                'address': '',
                'estimated_cost': '700.00',
                'description': '',
            },
        )

        self.assertRedirects(response, self.url('decisions'), fetch_redirect_response=False)
        stay.refresh_from_db()
        self.assertEqual(stay.destination, destination)

    def test_author_edits_own_destination(self):
        porto = self.destination(self.member)
        self.client.force_login(self.member)

        response = self.client.post(
            self.url('proposal_edit', 'destination', porto.pk),
            {'city': 'Braga', 'country': 'Portugal', 'description': 'Smaller, calmer.'},
        )

        self.assertRedirects(response, self.url('decisions'), fetch_redirect_response=False)
        porto.refresh_from_db()
        self.assertEqual((porto.city, porto.description), ('Braga', 'Smaller, calmer.'))
        self.assertEqual(porto.created_by, self.member)

    def test_edit_form_is_prefilled(self):
        stay = self.stay(self.member)
        self.client.force_login(self.member)

        response = self.client.get(self.url('proposal_edit', 'accommodation', stay.pk))

        self.assertContains(response, 'value="Casa do Pátio"')
        self.assertContains(response, 'Save changes')

    def test_someone_elses_proposal_cannot_be_edited(self):
        porto = self.destination(self.organizer)
        self.client.force_login(self.member)

        response = self.client.post(
            self.url('proposal_edit', 'destination', porto.pk),
            {'city': 'Braga', 'country': 'Portugal'},
        )

        self.assertEqual(response.status_code, 404)
        porto.refresh_from_db()
        self.assertEqual(porto.city, 'Porto')

    def test_approved_proposal_cannot_be_edited(self):
        porto = self.destination(self.member, status=ProposalStatus.APPROVED)
        self.client.force_login(self.member)

        response = self.client.post(
            self.url('proposal_edit', 'destination', porto.pk),
            {'city': 'Braga', 'country': 'Portugal'},
        )

        self.assertRedirects(response, self.url('decisions'), fetch_redirect_response=False)
        porto.refresh_from_db()
        self.assertEqual(porto.city, 'Porto')

    def test_closed_voting_blocks_editing(self):
        transfer = self.transfer(self.member)
        self.close_voting()
        self.client.force_login(self.member)

        self.client.post(
            self.url('proposal_edit', 'transfer', transfer.pk),
            {'name': 'Taxi', 'estimated_cost': '40'},
        )

        transfer.refresh_from_db()
        self.assertEqual(transfer.name, 'Shared van')

    def test_editing_a_rejected_proposal_sends_it_back_to_review(self):
        porto = self.destination(self.member, status=ProposalStatus.REJECTED)
        porto.rejection_reason = 'Too far'
        porto.save()
        self.client.force_login(self.member)

        self.client.post(
            self.url('proposal_edit', 'destination', porto.pk),
            {'city': 'Sintra', 'country': 'Portugal'},
        )

        porto.refresh_from_db()
        self.assertEqual(porto.status, ProposalStatus.PROPOSED)
        self.assertEqual(porto.rejection_reason, '')

    def test_decisions_page_offers_edit_only_on_own_proposals(self):
        mine = self.destination(self.member, city='Porto')
        theirs = self.destination(self.organizer, city='Faro')
        self.client.force_login(self.member)

        response = self.client.get(self.url('decisions'))

        self.assertContains(response, self.url('proposal_edit', 'destination', mine.pk))
        self.assertNotContains(response, self.url('proposal_edit', 'destination', theirs.pk))


class DeleteProposalTests(ProposalTestCase):
    """SCRUM-16: deleting a proposal deletes its votes too."""

    def test_author_deletes_own_proposal_and_its_votes(self):
        porto = self.destination(self.member, status=ProposalStatus.APPROVED)
        DestinationVote.objects.create(destination=porto, user=self.organizer, value=True)
        self.client.force_login(self.member)

        confirm = self.client.get(self.url('proposal_delete', 'destination', porto.pk))
        self.assertContains(confirm, 'Its 1 vote will be deleted too.')

        self.client.post(self.url('proposal_delete', 'destination', porto.pk))

        porto.refresh_from_db()
        self.assertEqual(porto.status, ProposalStatus.REMOVED)
        self.assertFalse(DestinationVote.objects.exists())
        self.assertEqual(self.client.get(self.url('decisions')).context['destinations'], [])

    def test_deleting_a_stay_frees_the_votes_cast_for_it(self):
        stay = self.stay(self.member, status=ProposalStatus.APPROVED)
        AccommodationVote.objects.create(
            trip=self.trip,
            destination=stay.destination,
            accommodation=stay,
            user=self.organizer,
        )
        self.client.force_login(self.member)

        self.client.post(self.url('proposal_delete', 'accommodation', stay.pk))

        self.assertFalse(AccommodationVote.objects.exists())

    def test_someone_elses_proposal_cannot_be_deleted(self):
        porto = self.destination(self.organizer)
        self.client.force_login(self.member)

        response = self.client.post(self.url('proposal_delete', 'destination', porto.pk))

        self.assertEqual(response.status_code, 404)
        porto.refresh_from_db()
        self.assertEqual(porto.status, ProposalStatus.PROPOSED)

    def test_closed_voting_blocks_deleting(self):
        porto = self.destination(self.member)
        self.close_voting()
        self.client.force_login(self.member)

        self.client.post(self.url('proposal_delete', 'destination', porto.pk))

        porto.refresh_from_db()
        self.assertEqual(porto.status, ProposalStatus.PROPOSED)

    def test_destination_takes_its_authors_activities_with_it(self):
        porto = self.destination(self.member, status=ProposalStatus.APPROVED)
        tram = self.activity(porto, self.member, status=ProposalStatus.APPROVED)
        ActivityScore.objects.create(activity=tram, user=self.organizer, score=4)
        self.client.force_login(self.member)

        self.client.post(self.url('proposal_delete', 'destination', porto.pk))

        tram.refresh_from_db()
        self.assertEqual(tram.status, ProposalStatus.REMOVED)
        self.assertFalse(ActivityScore.objects.exists())

    def test_destination_with_other_peoples_activities_cannot_be_deleted(self):
        porto = self.destination(self.member)
        self.activity(porto, self.organizer)
        self.client.force_login(self.member)

        self.client.post(self.url('proposal_delete', 'destination', porto.pk))

        porto.refresh_from_db()
        self.assertEqual(porto.status, ProposalStatus.PROPOSED)

    def test_chosen_destination_cannot_be_deleted(self):
        porto = self.destination(self.member, status=ProposalStatus.APPROVED)
        self.trip.final_destination = porto
        self.trip.save(update_fields=['final_destination'])
        self.client.force_login(self.member)

        self.client.post(self.url('proposal_delete', 'destination', porto.pk))

        porto.refresh_from_db()
        self.assertEqual(porto.status, ProposalStatus.APPROVED)


class ReviewProposalTests(ProposalTestCase):
    """SCRUM-17: only the organizer approves or rejects, with a reason."""

    def test_organizer_approves_a_proposal(self):
        stay = self.stay(self.member)
        self.client.force_login(self.organizer)

        response = self.client.post(
            self.url('proposal_review', 'accommodation', stay.pk), {'decision': 'approve'},
        )

        self.assertRedirects(response, self.url('proposals'), fetch_redirect_response=False)
        stay.refresh_from_db()
        self.assertEqual(stay.status, ProposalStatus.APPROVED)

    def test_rejecting_needs_a_reason(self):
        porto = self.destination(self.member)
        self.client.force_login(self.organizer)

        self.client.post(
            self.url('proposal_review', 'destination', porto.pk),
            {'decision': 'reject', 'reason': '  '},
        )

        porto.refresh_from_db()
        self.assertEqual(porto.status, ProposalStatus.PROPOSED)

    def test_rejected_proposal_stays_visible_with_its_reason(self):
        porto = self.destination(self.member)
        self.client.force_login(self.organizer)

        self.client.post(
            self.url('proposal_review', 'destination', porto.pk),
            {'decision': 'reject', 'reason': 'Flights are too expensive'},
        )

        porto.refresh_from_db()
        self.assertEqual(porto.status, ProposalStatus.REJECTED)
        self.client.force_login(self.member)
        response = self.client.get(self.url('decisions'))
        self.assertContains(response, 'Porto')
        self.assertContains(response, 'Rejected')
        self.assertContains(response, 'Flights are too expensive')

    def test_member_cannot_review(self):
        porto = self.destination(self.member)
        self.client.force_login(self.member)

        response = self.client.post(
            self.url('proposal_review', 'destination', porto.pk), {'decision': 'approve'},
        )

        self.assertEqual(response.status_code, 404)
        porto.refresh_from_db()
        self.assertEqual(porto.status, ProposalStatus.PROPOSED)

    def test_review_queue_lists_every_kind(self):
        porto = self.destination(self.member)
        self.activity(porto, self.member)
        self.stay(self.member)
        self.transfer(self.member)
        self.client.force_login(self.organizer)

        response = self.client.get(self.url('proposals'))

        self.assertEqual(len(response.context['proposals']['pending']), 4)
        for name in ('Porto', 'Tram ride', 'Casa do Pátio', 'Shared van'):
            self.assertContains(response, name)

    def test_closed_voting_blocks_review(self):
        porto = self.destination(self.member)
        self.close_voting()
        self.client.force_login(self.organizer)

        self.client.post(
            self.url('proposal_review', 'destination', porto.pk), {'decision': 'approve'},
        )

        porto.refresh_from_db()
        self.assertEqual(porto.status, ProposalStatus.PROPOSED)


class ApprovedOnlyVotingTests(ProposalTestCase):
    """SCRUM-18 and SCRUM-19: only approved proposals can be voted on."""

    def test_unapproved_destination_cannot_be_voted_on(self):
        porto = self.destination(self.member)
        self.client.force_login(self.member)

        page = self.client.get(self.url('decision', 'destination'))
        self.assertNotContains(page, 'Porto')
        self.client.post(
            self.url('decision', 'destination'),
            {'destination': porto.pk, 'value': 'yes'},
        )

        self.assertFalse(DestinationVote.objects.exists())

    def test_unapproved_activity_cannot_be_scored(self):
        porto = self.destination(self.member, status=ProposalStatus.APPROVED)
        tram = self.activity(porto, self.member)
        self.client.force_login(self.member)

        self.client.post(
            self.url('decision', 'activities'), {'activity': tram.pk, 'score': 5},
        )

        self.assertFalse(ActivityScore.objects.exists())

    def test_activity_at_a_rejected_destination_cannot_be_scored(self):
        porto = self.destination(self.member, status=ProposalStatus.REJECTED)
        tram = self.activity(porto, self.member, status=ProposalStatus.APPROVED)
        self.client.force_login(self.member)

        self.client.post(
            self.url('decision', 'activities'), {'activity': tram.pk, 'score': 5},
        )

        self.assertFalse(ActivityScore.objects.exists())


class StayAndTransferTests(ProposalTestCase):
    """Proposing and voting on stays and transfers: one pick per member per destination."""

    def test_member_proposes_a_stay(self):
        self.client.force_login(self.member)

        response = self.client.post(self.url('propose', 'accommodation'), {
            'destination': self.proposal_destination().pk,
            'name': 'Alfama Loft', 'address': 'Alfama',
            'estimated_cost': '936', 'description': '',
        })

        self.assertRedirects(response, self.url('decisions'), fetch_redirect_response=False)
        stay = AccommodationProposal.objects.get()
        self.assertEqual(
            (stay.name, stay.trip, stay.proposed_by, stay.status),
            ('Alfama Loft', self.trip, self.member, ProposalStatus.PROPOSED),
        )
        self.assertIsNotNone(stay.destination_id)

    def test_member_proposes_a_transfer(self):
        self.client.force_login(self.member)
        destination = self.proposal_destination()

        self.client.post(self.url('propose', 'transfer'), {
            'destination': destination.pk,
            'name': 'Metro', 'route': 'Airport to Baixa',
            'estimated_cost': '18', 'duration_minutes': '40',
        })

        transfer = TransferProposal.objects.get()
        self.assertEqual((transfer.name, transfer.duration_minutes), ('Metro', 40))
        self.assertEqual(transfer.proposed_by, self.member)
        self.assertEqual(transfer.destination, destination)

    def test_member_must_choose_a_destination_for_stay_and_transfer(self):
        self.client.force_login(self.member)
        self.proposal_destination()

        stay_response = self.client.post(self.url('propose', 'accommodation'), {
            'name': 'Casa do Pátio', 'estimated_cost': '900',
        })
        transfer_response = self.client.post(self.url('propose', 'transfer'), {
            'name': 'Metro', 'route': 'Airport to Baixa', 'estimated_cost': '18',
        })

        self.assertIn('destination', stay_response.context['form'].errors)
        self.assertIn('destination', transfer_response.context['form'].errors)
        self.assertFalse(AccommodationProposal.objects.exists())
        self.assertFalse(TransferProposal.objects.exists())

    def test_picking_another_stay_moves_the_vote(self):
        casa = self.stay(self.member, status=ProposalStatus.APPROVED)
        loft = self.stay(self.member, name='Alfama Loft', status=ProposalStatus.APPROVED)
        self.client.force_login(self.member)

        self.client.post(self.url('decision', 'stay'), {'option': casa.pk})
        self.client.post(self.url('decision', 'stay'), {'option': loft.pk})

        vote = AccommodationVote.objects.get()
        self.assertEqual((vote.user, vote.accommodation), (self.member, loft))
        self.assertEqual(vote.destination, casa.destination)

    def test_member_can_vote_once_per_destination(self):
        lisbon = self.destination(self.organizer, 'Lisbon', ProposalStatus.APPROVED)
        porto = self.destination(self.organizer, 'Porto', ProposalStatus.APPROVED)
        lisbon_stay = self.stay(
            self.member, 'Lisbon stay', ProposalStatus.APPROVED, lisbon,
        )
        porto_stay = self.stay(
            self.member, 'Porto stay', ProposalStatus.APPROVED, porto,
        )
        self.client.force_login(self.member)

        self.client.post(self.url('decision', 'stay'), {'option': lisbon_stay.pk})
        self.client.post(self.url('decision', 'stay'), {'option': porto_stay.pk})

        votes = AccommodationVote.objects.filter(user=self.member)
        self.assertEqual(votes.count(), 2)
        self.assertEqual(
            set(votes.values_list('destination_id', 'accommodation_id')),
            {
                (lisbon.pk, lisbon_stay.pk),
                (porto.pk, porto_stay.pk),
            },
        )

    def test_member_can_vote_once_per_destination_for_transfers(self):
        lisbon = self.destination(self.organizer, 'Lisbon', ProposalStatus.APPROVED)
        porto = self.destination(self.organizer, 'Porto', ProposalStatus.APPROVED)
        lisbon_transfer = self.transfer(
            self.member, 'Lisbon transfer', ProposalStatus.APPROVED, lisbon,
        )
        porto_transfer = self.transfer(
            self.member, 'Porto transfer', ProposalStatus.APPROVED, porto,
        )
        self.client.force_login(self.member)

        self.client.post(self.url('decision', 'transfers'), {'option': lisbon_transfer.pk})
        self.client.post(self.url('decision', 'transfers'), {'option': porto_transfer.pk})

        votes = TransferVote.objects.filter(user=self.member)
        self.assertEqual(votes.count(), 2)
        self.assertEqual(
            set(votes.values_list('destination_id', 'transfer_id')),
            {
                (lisbon.pk, lisbon_transfer.pk),
                (porto.pk, porto_transfer.pk),
            },
        )

    def test_unapproved_transfer_cannot_be_voted_on(self):
        van = self.transfer(self.member)
        self.client.force_login(self.member)

        self.client.post(self.url('decision', 'transfers'), {'option': van.pk})

        self.assertFalse(TransferVote.objects.exists())

    def test_closed_voting_blocks_transfer_votes(self):
        van = self.transfer(self.member, status=ProposalStatus.APPROVED)
        self.close_voting()
        self.client.force_login(self.member)

        self.client.post(self.url('decision', 'transfers'), {'option': van.pk})

        self.assertFalse(TransferVote.objects.exists())

    def test_only_the_organizer_sees_who_voted_for_what(self):
        van = self.transfer(self.member, status=ProposalStatus.APPROVED)
        TransferVote.objects.create(
            trip=self.trip,
            destination=van.destination, transfer=van, user=self.member,
        )

        self.client.force_login(self.organizer)
        organizer_page = self.client.get(self.url('decision', 'transfers'))
        self.client.force_login(self.member)
        member_page = self.client.get(self.url('decision', 'transfers'))

        self.assertContains(organizer_page, 'Voted by:')
        self.assertContains(organizer_page, 'Bogdan')
        self.assertNotContains(member_page, 'Voted by:')
        self.assertContains(member_page, 'Your pick')
