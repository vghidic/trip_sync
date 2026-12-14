"""The itinerary window: generate, read and approve the trip's itinerary."""

from collections import defaultdict

from django.contrib import messages
from django.http import Http404
from django.shortcuts import redirect, render
from django.utils import timezone

from trips.models import Itinerary, ProposalStatus
from web.db_context import short_date
from web.views.common import _shell_for_trip, _trip_for_member

from .algorithm import PlanError, activity_meta, format_hours, format_money
from .forms import PlanForm, hour_choices, pinnable
from .generator import approve, cents, generate, limits_for, plan_for


def itinerary_window(request, slug):
    """Every member sees the itinerary and why each activity is in or out
    (FR-22, FR-23); the organizer sets the limits, generates it (FR-20,
    FR-21) and approves it (FR-25)."""
    trip = _trip_for_member(slug, request.user)
    is_organizer = trip.organizer_id == request.user.pk
    plan = plan_for(trip)
    form = PlanForm(instance=plan, trip=trip) if is_organizer else None
    preview = None

    if request.method == 'POST':
        if not is_organizer:
            raise Http404('Only the organizer can generate or approve the itinerary.')
        if trip.final_destination_id is None:
            messages.error(request, 'Choose the final destination before generating the itinerary.')
            return redirect('planner:itinerary', slug=slug)

        if request.POST.get('action') == 'approve':
            if approve(trip, request.user) is None:
                messages.error(request, 'Generate the itinerary before approving it.')
            else:
                messages.success(request, 'The itinerary is approved.')
            return redirect('planner:itinerary', slug=slug)

        form = PlanForm(request.POST, instance=plan, trip=trip)
        if form.is_valid():
            plan = form.save()
            try:
                result, itinerary = generate(trip, plan, request.user)
            except PlanError as error:
                # The settings stay saved, so the form shows what to change.
                messages.error(request, str(error))
                return redirect('planner:itinerary', slug=slug)
            if itinerary is not None:
                messages.success(
                    request,
                    f'The itinerary is generated: {len(result.chosen)} '
                    f'activit{"y" if len(result.chosen) == 1 else "ies"}. '
                    f'Approve it when the group is happy with it.',
                )
                return redirect('planner:itinerary', slug=slug)
            messages.error(
                request,
                'No activity fits the limits, so the itinerary was not changed. '
                'The reasons are below.',
            )
            preview = result
            form = PlanForm(instance=plan, trip=trip)

    context = _shell_for_trip('itinerary', trip)
    context.update({
        'nav_section': 'trips',
        'window': _window(trip, plan, preview, is_organizer),
        'settings': _settings(trip, plan, form),
        'form': form,
        'is_organizer': is_organizer,
    })
    return render(request, 'planner/itinerary_window.html', context)


def _mean(activity):
    scores = [score.score for score in activity.scores.all()]
    return sum(scores) / len(scores) if scores else None


def _window(trip, plan, preview, is_organizer):
    """What the window shows: the itinerary by day, what is left out, the totals."""
    window = {
        'has_destination': trip.final_destination_id is not None,
        'voting_open': trip.voting_closed_at is None,
        'status': '',
        'note': '',
        'days': [],
        'excluded': [],
        'meters': [],
        'score': None,
        'can_approve': False,
        'unsaved': preview is not None,
        'legacy': False,
    }
    if not window['has_destination']:
        return window

    limits = limits_for(trip, plan)
    itinerary = None
    if preview is not None:
        items = []
        window['excluded'] = preview.excluded
        window['status'] = 'Not saved'
    else:
        itinerary = Itinerary.objects.filter(destination_id=trip.final_destination_id).first()
        items = list(
            itinerary.items.select_related('activity').prefetch_related('activity__scores')
        ) if itinerary else []
        if plan.generated_at:
            window['excluded'] = plan.excluded
        if items:
            window['status'] = 'Approved' if itinerary.approved_at else 'Draft'
            window['legacy'] = plan.generated_at is None

    by_day = defaultdict(list)
    spent = 0
    total_score = 0
    for item in items:
        start = timezone.localtime(item.start_at)
        mean = _mean(item.activity)
        spent += cents(item.activity.estimated_cost)
        total_score += mean or 0
        warning = ''
        if item.activity.status != ProposalStatus.APPROVED:
            warning = (
                f'Since the itinerary was generated, this activity was '
                f'{item.activity.get_status_display().lower()}. Generate it again.'
            )
        by_day[start.date()].append({
            'time': f'{start:%H:%M}',
            'name': item.activity.name,
            'meta': activity_meta(
                start, item.duration_minutes,
                cents(item.activity.estimated_cost), trip.currency,
            ),
            'reason': item.reason,
            'warning': warning,
            'score': f'{mean:.1f}' if mean is not None else '—',
            'minutes': item.duration_minutes,
        })

    busiest = 0
    for day in sorted(by_day):
        entries = by_day[day]
        minutes = sum(entry['minutes'] for entry in entries)
        busiest = max(busiest, minutes)
        window['days'].append({
            'title': f'{day:%A, %B} {day.day}',
            'note': (
                f'{len(entries)} plan{"" if len(entries) == 1 else "s"} · '
                f'{format_hours(minutes)} of {format_hours(limits.day_minutes)}'
            ),
            'entries': entries,
        })

    if items:
        window['meters'] = [
            {
                'label': 'Activity budget',
                'value': (
                    f'{format_money(spent, trip.currency)} of '
                    f'{format_money(limits.budget, trip.currency)}'
                ),
                'pct': min(100, spent * 100 // limits.budget) if limits.budget else 0,
                'note': f'{format_money(limits.budget - spent, trip.currency)} left',
            },
            {
                'label': 'Busiest day',
                'value': f'{format_hours(busiest)} of {format_hours(limits.day_minutes)}',
                'pct': min(100, busiest * 100 // limits.day_minutes),
                'note': f'{len(window["days"])} day{"" if len(window["days"]) == 1 else "s"} with plans',
            },
        ]
        window['score'] = {
            'label': 'Total group score',
            'value': f'{total_score:.1f}',
            'note': 'The sum of the average scores; the algorithm maximises it.',
        }

    if plan.generated_at and items:
        who = plan.generated_by
        window['note'] = (
            f'Generated {short_date(timezone.localtime(plan.generated_at))}'
            + (f' by {who.get_full_name() or who.get_username()}' if who else '')
        )
    window['can_approve'] = bool(
        is_organizer and itinerary and items and itinerary.approved_at is None
    )
    return window


def _settings(trip, plan, form):
    """The limits as the organizer's form shows them, and as members read them."""
    if form is not None and form.is_bound:
        pinned = {int(v) for v in form.data.getlist('pinned') if v.isdigit()}
        daily_budget = form.data.get('daily_budget', '')
        day_hours = form.data.get('day_hours', '')
        day_hours = int(day_hours) if day_hours.isdigit() else plan.day_hours
    else:
        pinned = set(plan.pinned.values_list('pk', flat=True)) if plan.pk else set()
        daily_budget = (
            f'{plan.daily_budget:f}'.removesuffix('.00') if plan.daily_budget else ''
        )
        day_hours = plan.day_hours

    pins = []
    for activity in pinnable(trip).prefetch_related('scores'):
        start = timezone.localtime(activity.start_at)
        mean = _mean(activity)
        meta = activity_meta(
            start, activity.duration_minutes,
            cents(activity.estimated_cost), trip.currency,
        )
        pins.append({
            'id': activity.pk,
            'name': activity.name,
            'meta': f'{meta} · score {mean:.1f}' if mean is not None else f'{meta} · not scored',
            'checked': activity.pk in pinned,
        })

    summary = [f'Up to {format_hours(plan.day_hours * 60)} of plans a day']
    if plan.daily_budget:
        summary.append(
            f'at most {format_money(cents(plan.daily_budget), trip.currency)} a day'
        )
    pinned_names = [pin['name'] for pin in pins if pin['id'] in (
        set(plan.pinned.values_list('pk', flat=True)) if plan.pk else set()
    )]
    if pinned_names:
        summary.append('always including ' + ', '.join(pinned_names))

    return {
        'pins': pins,
        'daily_budget': daily_budget,
        'day_hours': day_hours,
        'hour_choices': [
            {'value': hours, 'label': f'{hours} h', 'note': note}
            for hours, note in hour_choices(plan)
        ],
        'currency': trip.currency,
        'summary': ' · '.join(summary) + '.',
        'budget': format_money(cents(trip.total_budget), trip.currency),
    }
