"""Trip listing, overview, itinerary, and creation views.

The first three creation steps stay in the session; the trip is saved at the
budget step before invite links are managed.
"""

from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from django.core.mail import send_mail
from django.db import transaction
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone

from trips.models import ActivityProposal, Destination, ProposalStatus, Trip

from ..db_context import (
    create_invitation,
    itinerary_context,
    short_date,
    trip_context,
)
from ..forms import (
    TRIP_CURRENCIES,
    TripBasicsForm,
    TripBudgetForm,
    TripDatesForm,
    TripInviteForm,
)
from ..ui_data import ui
from .common import _segments, _shell_for_trip, _trip_for_member


def _people(count):
    return f'{count} person' if count == 1 else f'{count} people'


def trips(request):
    """The trips the signed-in user belongs to, newest first (R-04)."""
    my_trips = list(
        request.user.trips.select_related('final_destination')
        .prefetch_related('participants')
        .order_by('-created_at')
    )
    featured = my_trips[0] if my_trips else None
    if featured:
        context = _shell_for_trip('trips', featured)
    else:
        context = {'trip': None, 'active_tab': 'trips'}
    context.update(
        {
            'nav_section': 'trips',
            'other_trips': [
                {
                    'slug': other.slug,
                    'name': other.name,
                    'meta': f'{short_date(other.departure_date)}–'
                    f'{short_date(other.return_date)} · '
                    f'{_people(other.participants.count())}',
                    'status': 'Organizer'
                    if other.organizer_id == request.user.pk
                    else 'Planning',
                    'photo': other.final_destination.city.lower()
                    if other.final_destination
                    else 'default',
                }
                for other in my_trips[1:]
            ],
            'next_decision': ui.NEXT_DECISION if featured else {},
            'trip_progress': _segments(
                context['trip']['decisions_settled'],
                context['trip']['decisions_total'],
            )
            if featured
            else [],
        }
    )
    return render(request, 'web/trips/trips.html', context)


def trip_overview(request, slug):
    trip = _trip_for_member(slug, request.user)
    trip_data = trip_context(trip)
    destinations = trip.destinations.exclude(
        status__in=[ProposalStatus.REJECTED, ProposalStatus.REMOVED],
    )
    activities = ActivityProposal.objects.filter(
        destination__trip=trip,
    ).exclude(
        status__in=[
            ProposalStatus.REJECTED,
            ProposalStatus.REMOVED,
        ]
    )
    destination_count = destinations.count()
    activity_count = activities.count()
    activity_destination_count = activities.values('destination_id').distinct().count()
    decisions_url = reverse('web:decisions', args=[trip.slug])
    destination = trip.final_destination
    if destination:
        destination_summary = f'{destination.city}, {destination.country} is selected.'
    elif destination_count:
        destination_label = 'proposal' if destination_count == 1 else 'proposals'
        destination_summary = (
            f'{destination_count} destination {destination_label} to consider.'
        )
    else:
        destination_summary = 'No destination proposals yet.'
    if activity_count:
        activity_label = 'activity' if activity_count == 1 else 'activities'
        destination_label = (
            'destination' if activity_destination_count == 1 else 'destinations'
        )
        activity_summary = (
            f'{activity_count} {activity_label} proposed across '
            f'{activity_destination_count} {destination_label}.'
        )
    else:
        activity_summary = 'No activity proposals yet.'
    context = _shell_for_trip('overview', trip)
    context.update(
        {
            'nav_section': 'trips',
            'next_decisions': [
                {
                    'label': 'Destination',
                    'title': 'Choose a destination',
                    'summary': destination_summary,
                    'status': 'Selected' if destination else 'Open',
                    'icon': 'pin',
                    'cta': 'Review destinations',
                    'url': decisions_url,
                },
                {
                    'label': 'Activities',
                    'title': 'Choose activities',
                    'summary': activity_summary,
                    'status': 'Open',
                    'icon': 'list',
                    'cta': 'Review activities',
                    'url': decisions_url,
                },
            ],
            'destination_count': destination_count,
            'activity_count': activity_count,
            'is_organizer': request.user.pk == trip.organizer_id,
            'trip_progress': _segments(
                trip_data['decisions_settled'],
                trip_data['decisions_total'],
            ),
        }
    )
    return render(request, 'web/trips/trip_overview.html', context)


def itinerary(request, slug):
    trip = _trip_for_member(slug, request.user)
    context = _shell_for_trip('itinerary', trip)
    context.update(
        {
            'nav_section': 'trips',
            'itinerary': itinerary_context(trip, request.GET.get('day')),
            'view': 'list',
        }
    )
    return render(request, 'web/itinerary/itinerary.html', context)


NEW_TRIP_STEPS = [
    {
        'slug': 'basics',
        'label': 'Basics',
        'title': 'Trip basics',
        'lede': 'A name, and where you\u2019re going if you already know.',
        'next': 'Continue',
    },
    {
        'slug': 'when',
        'label': 'Dates',
        'title': 'When are you going?',
        'lede': 'Pick the days. The length of the trip follows from them.',
        'next': 'Continue',
    },
    {
        'slug': 'budget',
        'label': 'Budget',
        'title': 'The budget',
        'lede': 'What the group is ready to spend on activities, in total.',
        'next': 'Create trip',
    },
    {
        'slug': 'invite',
        'label': 'Invite',
        'title': 'Who\u2019s coming?',
        'lede': 'Invite people by email or send them the group link. '
        'You can come back to this later.',
        'next': 'Done',
    },
]

NEW_TRIP_FORMS = {
    'basics': TripBasicsForm,
    'when': TripDatesForm,
    'budget': TripBudgetForm,
}

NEW_TRIP_DRAFT_KEY = 'new_trip_draft'

NEW_TRIP_CREATED_KEY = 'new_trip_created'


def _parse_date(value):
    try:
        return date.fromisoformat(value or '')
    except (TypeError, ValueError):
        return None


def _trip_span(start, end):
    """'4 days, 3 nights' for two ISO dates, or None if they don't make sense."""
    start, end = _parse_date(start), _parse_date(end)
    if not start or not end or end < start:
        return None
    nights = (end - start).days
    days = nights + 1
    return (
        f'{days} day{"s" if days != 1 else ""}, '
        f'{nights} night{"s" if nights != 1 else ""}'
    )


def _per_person(total, group_size):
    return (Decimal(total) / int(group_size)).quantize(
        Decimal('0.01'),
        rounding=ROUND_HALF_UP,
    )


def _draft_values(source):
    """What the step templates show in their fields, plus derived hints."""
    values = {
        'name': '',
        'description': '',
        'city': '',
        'country': '',
        'start': '',
        'end': '',
        'budget': '',
        'currency': TRIP_CURRENCIES[0],
        'group_size': '',
    }
    values.update({k: v for k, v in source.items() if k in values})
    values['currencies'] = TRIP_CURRENCIES
    values['span'] = (
        _trip_span(values['start'], values['end'])
        or 'Pick both days to see how long the trip is.'
    )
    budget_form = TripBudgetForm(values)
    if budget_form.is_valid():
        cleaned = budget_form.cleaned_data
        values['per_person'] = (
            f'{_per_person(cleaned["budget"], cleaned["group_size"])} '
            f'{cleaned["currency"]} per person'
        )
    return values


def _draft_summary(draft):
    """The 'Your trip so far' rail."""
    start, end = _parse_date(draft.get('start')), _parse_date(draft.get('end'))
    dates = None
    if start and end:
        dates = (
            f'{short_date(start)} – {short_date(end)}, {end.year} · '
            f'{_trip_span(draft["start"], draft["end"])}'
        )
    budget = None
    if draft.get('budget') and draft.get('group_size'):
        budget = (
            f'{draft["budget"]} {draft.get("currency", "")} · '
            f'{_per_person(draft["budget"], draft["group_size"])} per person, '
            f'{draft["group_size"]} people'
        )
    destination = None
    if draft.get('city'):
        destination = f'{draft["city"]}, {draft.get("country", "")}'
    elif draft.get('name'):
        destination = 'Not decided: the group will propose and vote'
    return [
        {'label': 'Name', 'value': draft.get('name'), 'pending': 'Not named yet'},
        {'label': 'Destination', 'value': destination, 'pending': 'Not set yet'},
        {'label': 'Dates', 'value': dates, 'pending': 'Not set yet'},
        {'label': 'Budget', 'value': budget, 'pending': 'Not set yet'},
    ]


def _first_invalid_step(draft):
    """Index of the first step whose saved answers don't validate, or None."""
    for index, step in enumerate(NEW_TRIP_STEPS):
        form_class = NEW_TRIP_FORMS.get(step['slug'])
        if form_class and not form_class(draft).is_valid():
            return index
    return None


def _create_trip(user, draft):
    """Write the finished draft to the database. The creator is the organizer."""
    cleaned = {}
    for form_class in NEW_TRIP_FORMS.values():
        form = form_class(draft)
        form.is_valid()
        cleaned.update(form.cleaned_data)
    with transaction.atomic():
        trip = Trip(
            name=cleaned['name'],
            description=cleaned['description'],
            organizer=user,
            departure_date=cleaned['start'],
            return_date=cleaned['end'],
            budget_per_person=_per_person(cleaned['budget'], cleaned['group_size']),
            currency=cleaned['currency'],
        )
        trip.clean()
        # Trip.save() also adds the organizer as a participant.
        trip.save()
        if cleaned['city']:
            Destination.objects.create(
                trip=trip,
                city=cleaned['city'],
                country=cleaned['country'],
                created_by=user,
            )
    return trip


def new_trip(request, step='basics'):
    """The organizer's create-a-trip flow (FR-03 .. FR-05), one step per page.

    Answers are kept in the session until the last step, then the trip is
    created with the signed-in user as its organizer.
    """
    slugs = [s['slug'] for s in NEW_TRIP_STEPS]
    if step not in slugs:
        raise Http404('Unknown step')
    if step == 'invite':
        return _new_trip_invite(request)
    index = slugs.index(step)
    form_class = NEW_TRIP_FORMS[step]
    draft = request.session.get(NEW_TRIP_DRAFT_KEY, {})

    # No skipping ahead past a step that hasn't been filled in yet.
    first_invalid = _first_invalid_step(draft)
    if first_invalid is not None and index > first_invalid:
        return redirect('web:new_trip_step', step=slugs[first_invalid])

    if request.method == 'POST':
        form = form_class(request.POST)
        if form.is_valid():
            for field, value in form.cleaned_data.items():
                draft[field] = '' if value is None else str(value)
            request.session[NEW_TRIP_DRAFT_KEY] = draft
            if slugs[index + 1] in NEW_TRIP_FORMS:
                return redirect('web:new_trip_step', step=slugs[index + 1])

            first_invalid = _first_invalid_step(draft)
            if first_invalid is not None:
                # E.g. the start date went by while the draft sat in the session.
                return redirect('web:new_trip_step', step=slugs[first_invalid])
            trip = _create_trip(request.user, draft)
            del request.session[NEW_TRIP_DRAFT_KEY]
            request.session[NEW_TRIP_CREATED_KEY] = {'slug': trip.slug, 'draft': draft}
            return redirect('web:new_trip_step', step='invite')
        values = _draft_values(request.POST.dict())
    else:
        # Show earlier answers, and their errors if they no longer hold.
        has_answers = any(field in draft for field in form_class.base_fields)
        form = form_class(draft) if has_answers else form_class()
        values = _draft_values(draft)

    return _render_new_trip_step(
        request,
        index,
        {
            'form': form,
            'draft': values,
            'summary_source': draft,
        },
    )


def _render_new_trip_step(request, index, extra):
    steps = [
        dict(data, number=i + 1, is_done=i < index, is_current=i == index)
        for i, data in enumerate(NEW_TRIP_STEPS)
    ]
    slugs = [s['slug'] for s in NEW_TRIP_STEPS]
    context = {
        'active_tab': '',
        'nav_section': 'trips',
        'steps': steps,
        'step': steps[index],
        'step_number': index + 1,
        'step_total': len(steps),
        'prev_slug': slugs[index - 1] if index else None,
        'summary': [
            dict(item, filled=bool(item['value']))
            for item in _draft_summary(extra.pop('summary_source'))
        ],
    }
    context.update(extra)
    return render(request, 'web/trips/new_trip_%s.html' % slugs[index], context)


def _send_invite_email(request, trip, email, token):
    inviter = request.user.get_full_name() or request.user.email
    link = request.build_absolute_uri(reverse('web:join', args=[token]))
    send_mail(
        subject=f'{inviter} invited you to {trip.name} on Trip Sync',
        message=(
            f'{inviter} is planning "{trip.name}" and wants you along.\n\n'
            f'Join the group here: {link}\n'
        ),
        from_email=None,
        recipient_list=[email],
        fail_silently=True,
    )


def _new_trip_invite(request):
    """Step 4 (FR-06): invite people to the trip this flow just created.

    Emails get their own invitation each. The group link is one more
    invitation without an email; making a new one revokes the old (NFR-02).
    Its raw token is shown once, when it is made, and only its hash is kept.
    Only the organizer who created the trip gets here.
    """
    created = request.session.get(NEW_TRIP_CREATED_KEY) or {}
    trip = Trip.objects.filter(
        slug=created.get('slug'),
        organizer=request.user,
    ).first()
    if trip is None:
        return redirect('web:new_trip')

    def active_group_links():
        return trip.invitations.filter(
            email='',
            revoked_at__isnull=True,
            accepted_at__isnull=True,
        )

    # The raw group-link token is never stored, not even in the session: like
    # the read-only link, it is shown once, on the response that creates it.
    new_link_token = None
    form = TripInviteForm(trip=trip, inviter=request.user)
    if request.method == 'POST':
        action = request.POST.get('action', 'add')
        if action == 'done':
            del request.session[NEW_TRIP_CREATED_KEY]
            return redirect('web:trip_overview', slug=trip.slug)
        if action == 'new_link':
            # Rendered straight away, not redirected: this response is the one
            # time the new link is shown.
            active_group_links().update(revoked_at=timezone.now())
            new_link_token = create_invitation(trip, request.user)
        elif action.startswith('remove:'):
            pk = action.partition(':')[2]
            if pk.isdigit():
                trip.invitations.filter(
                    pk=int(pk),
                    revoked_at__isnull=True,
                ).exclude(email='').update(revoked_at=timezone.now())
            return redirect('web:new_trip_step', step='invite')
        else:
            form = TripInviteForm(request.POST, trip=trip, inviter=request.user)
            if form.is_valid():
                email = form.cleaned_data['invite']
                token = create_invitation(trip, request.user, email)
                _send_invite_email(request, trip, email, token)
                return redirect('web:new_trip_step', step='invite')

    if new_link_token is None and not active_group_links().exists():
        new_link_token = create_invitation(trip, request.user)
    members = [user for user in trip.participants.all() if user.pk != request.user.pk]
    member_emails = {user.email.lower() for user in members}
    index = [s['slug'] for s in NEW_TRIP_STEPS].index('invite')
    return _render_new_trip_step(
        request,
        index,
        {
            'form': form,
            'trip_slug': trip.slug,
            'steps_locked': True,
            'skip_url': reverse('web:trip_overview', args=[trip.slug]),
            'invited': [
                invitation
                for invitation in trip.invitations.filter(
                    revoked_at__isnull=True,
                    accepted_at__isnull=True,
                )
                .exclude(email='')
                .order_by('created_at')
                if invitation.email.lower() not in member_emails
            ],
            'members': members,
            'invite_link': request.build_absolute_uri(
                reverse('web:join', args=[new_link_token]),
            )
            if new_link_token
            else '',
            'summary_source': created.get('draft', {}),
        },
    )
