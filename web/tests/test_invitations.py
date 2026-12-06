"""Tests for trip invitations and joining."""

from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core import mail
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from trips.models import Trip, TripParticipant


class InviteStepTests(TestCase):
    """Inviting people while creating the trip (FR-06)."""

    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username='ana@example.com',
            email='ana@example.com',
            password='a-long-secret-1',
            first_name='Ana',
        )
        self.client.force_login(self.user)
        start = timezone.localdate() + timedelta(days=10)

        def url(step):
            return reverse('web:new_trip_step', args=[step])

        self.client.post(url('basics'), {'name': 'Munte'})
        self.client.post(
            url('when'),
            {
                'start': start.isoformat(),
                'end': (start + timedelta(days=2)).isoformat(),
            },
        )
        self.client.post(
            url('budget'),
            {
                'budget': '900',
                'currency': 'RON',
                'group_size': '3',
            },
        )
        self.trip = Trip.objects.get()
        self.url = url('invite')

    def invite(self, email):
        return self.client.post(self.url, {'action': 'add', 'invite': email})

    def test_group_link_is_shown_once_and_stored_as_hash(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        link = response.context['invite_link']
        self.assertIn('/join/', link)
        token = link.rstrip('/').rsplit('/', 1)[1]
        invitation = self.trip.invitations.get(email='')
        self.assertNotEqual(invitation.token_hash, token)
        self.assertNotIn(token, str(dict(self.client.session)))

        # Reloading shows no link and makes no second one.
        response = self.client.get(self.url)
        self.assertEqual(response.context['invite_link'], '')
        self.assertEqual(self.trip.invitations.filter(email='').count(), 1)

    def test_invite_by_email_creates_invitation_and_sends_mail(self):
        response = self.invite('Dan@Example.com')
        self.assertRedirects(response, self.url, fetch_redirect_response=False)
        invitation = self.trip.invitations.get(email='dan@example.com')
        self.assertEqual(invitation.created_by, self.user)
        self.assertTrue(invitation.is_active)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ['dan@example.com'])
        self.assertIn('/join/', mail.outbox[0].body)
        self.assertContains(self.client.get(self.url), 'dan@example.com')

    def test_invalid_duplicate_and_own_email_are_rejected(self):
        self.invite('dan@example.com')
        for email in ('not-an-email', 'DAN@example.com', 'ana@example.com'):
            response = self.invite(email)
            self.assertEqual(response.status_code, 200, email)
            self.assertIn('invite', response.context['form'].errors, email)
        self.assertEqual(self.trip.invitations.exclude(email='').count(), 1)

    def test_removing_an_invite_revokes_it(self):
        self.invite('dan@example.com')
        invitation = self.trip.invitations.get(email='dan@example.com')
        self.client.post(self.url, {'action': f'remove:{invitation.pk}'})
        invitation.refresh_from_db()
        self.assertFalse(invitation.is_active)
        self.assertNotContains(self.client.get(self.url), 'dan@example.com')

    def test_new_link_revokes_the_old_one(self):
        self.client.get(self.url)
        old = self.trip.invitations.get(email='')
        response = self.client.post(self.url, {'action': 'new_link'})
        self.assertEqual(response.status_code, 200)
        self.assertIn('/join/', response.context['invite_link'])
        self.assertFalse(response.context['form'].errors)
        old.refresh_from_db()
        self.assertFalse(old.is_active)
        self.assertEqual(
            self.trip.invitations.filter(email='', revoked_at__isnull=True).count(),
            1,
        )

    def test_invited_person_joins_the_right_trip(self):
        self.invite('dan@example.com')
        link = mail.outbox[0].body.split('Join the group here: ')[1].split()[0]
        self.client.logout()

        response = self.client.get(link)
        self.assertContains(response, 'Join Munte')
        response = self.client.post(
            link,
            {
                'name': 'Dan Pop',
                'email': 'dan@example.com',
                'password': 'a-long-secret-2',
            },
        )
        dan = get_user_model().objects.get(email='dan@example.com')
        self.assertTrue(
            TripParticipant.objects.filter(trip=self.trip, user=dan).exists()
        )

        # Back on the invite page, Dan shows as joined, not as still invited.
        self.client.force_login(self.user)
        session = self.client.session
        session['new_trip_created'] = {'slug': self.trip.slug, 'draft': {}}
        session.save()
        response = self.client.get(self.url)
        self.assertEqual(response.context['members'], [dan])
        self.assertEqual(response.context['invited'], [])

    def test_revoked_link_goes_to_expired_page(self):
        self.invite('dan@example.com')
        link = mail.outbox[0].body.split('Join the group here: ')[1].split()[0]
        self.client.post(
            self.url,
            {
                'action': f'remove:{self.trip.invitations.get(email="dan@example.com").pk}',
            },
        )
        self.client.logout()
        self.assertRedirects(
            self.client.get(link),
            reverse('web:join_expired'),
            fetch_redirect_response=False,
        )

    def test_only_the_creator_reaches_the_invite_step(self):
        other = get_user_model().objects.create_user(
            username='dan@example.com',
            email='dan@example.com',
            password='a-long-secret-3',
        )
        self.client.force_login(other)
        self.assertRedirects(
            self.client.get(self.url),
            reverse('web:new_trip'),
            fetch_redirect_response=False,
        )

    def test_overview_shows_budget_per_person(self):
        response = self.client.get(reverse('web:trip_overview', args=[self.trip.slug]))
        self.assertContains(response, '300 RON / person')
