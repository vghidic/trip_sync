"""The itinerary algorithm (FR-19 to FR-22), on plain values.

Every activity already has a fixed start time and duration, so generating the
itinerary means choosing which activities go in:

    maximise    the sum of the group scores (each one the mean of the 1-5
                scores the activity got, R-09)
    subject to  no two chosen activities overlap,
                the chosen activities cost at most the budget (R-01, NFR-04),
                each day holds at most the allowed hours of plans (R-11),
                each day costs at most the daily cap, if one is set (FR-21),
                every pinned activity is chosen (FR-21).

Days only affect each other through the budget, so the search runs in two
exact steps:

1. Per block (one day, or several days joined by an activity that runs past
   midnight into another one), a weighted interval-scheduling DP lists every
   non-dominated way to fill the block.
2. A multiple-choice knapsack takes one way per block and keeps the total
   within the budget.

Nothing here touches the database; ``planner.generator`` loads a trip into
``Candidate`` values and saves the result.
"""

from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from fractions import Fraction


class PlanError(Exception):
    """The itinerary cannot be generated. The message tells the organizer why."""


@dataclass(frozen=True)
class Candidate:
    """An approved activity the algorithm may choose."""

    id: int
    name: str
    start: datetime         # local time
    end: datetime
    day: date               # the day it starts on; its minutes count there
    minutes: int
    cost: int               # in cents
    score: Fraction         # group score: the mean of its 1-5 scores
    votes: int
    pinned: bool = False


@dataclass(frozen=True)
class Limits:
    budget: int                     # cents, for all activities together
    day_minutes: int
    day_budget: int | None = None   # cents per day, or None for no cap
    currency: str = ''


# ---- Formatting ------------------------------------------------------------

def format_money(cents, currency):
    text = f'{Decimal(cents) / 100:,.2f}'.removesuffix('.00')
    return f'{text} {currency}'.strip()


def format_hours(minutes):
    hours, rest = divmod(minutes, 60)
    if not rest:
        return f'{hours} h'
    if not hours:
        return f'{rest} min'
    return f'{hours} h {rest} min'


def format_day(value):
    return f'{value:%a %b} {value.day}'


def activity_meta(start, minutes, cost, currency):
    """'Sat Jun 19 · 10:00 · 2 h · 30 EUR', shown under an activity's name."""
    return (
        f'{format_day(start.date())} · {start:%H:%M} · '
        f'{format_hours(minutes)} · {format_money(cost, currency)}'
    )


def _clock(candidate):
    return f'{candidate.start:%H:%M}–{candidate.end:%H:%M}'


def _votes(count):
    return f'{count} vote{"" if count == 1 else "s"}'


def _quoted(candidates):
    names = [f'“{candidate.name}”' for candidate in candidates]
    if len(names) == 1:
        return names[0]
    return ', '.join(names[:-1]) + f' and {names[-1]}'


# ---- Choosing --------------------------------------------------------------

def _overlaps(a, b):
    return a.start < b.end and b.start < a.end


@dataclass(frozen=True)
class _Fill:
    """One way to fill a block: per-day minutes and spend, and what is in it."""

    score: Fraction
    minutes: tuple
    spend: tuple
    chosen: tuple

    @property
    def cost(self):
        return sum(self.spend)


def _dominates(a, b):
    return (
        a.score >= b.score
        and all(x <= y for x, y in zip(a.minutes, b.minutes))
        and all(x <= y for x, y in zip(a.spend, b.spend))
    )


def _prune(fills):
    """Drop every fill another one beats: as good a score, no more time or money.

    Sorting puts any fill that dominates another before it, so one pass is
    enough, and among identical fills the first one found stays.
    """
    kept = []
    for fill in sorted(fills, key=lambda f: (-f.score, sum(f.minutes), f.cost)):
        if not any(_dominates(other, fill) for other in kept):
            kept.append(fill)
    return kept


def _pareto(options):
    """Keep (cost, score, chosen) options that score more than every cheaper one."""
    kept = []
    for option in sorted(options, key=lambda o: (o[0], -o[1])):
        if not kept or option[1] > kept[-1][1]:
            kept.append(option)
    return kept


def _blocks(candidates):
    """Group the candidates by day, joining days an overnight activity links."""
    parent = {candidate.day: candidate.day for candidate in candidates}

    def find(day):
        while parent[day] != day:
            parent[day] = parent[parent[day]]
            day = parent[day]
        return day

    for a in candidates:
        for b in candidates:
            if a.day < b.day and _overlaps(a, b):
                parent[find(b.day)] = find(a.day)

    blocks = defaultdict(list)
    for candidate in candidates:
        blocks[find(candidate.day)].append(candidate)
    return [blocks[day] for day in sorted(blocks)]


def _bump(values, index, amount):
    return values[:index] + (values[index] + amount,) + values[index + 1:]


def _fill_block(block, limits):
    """Every non-dominated way to fill one block (weighted interval scheduling).

    Activities are sorted by end time. ``fills[k]`` holds the ways to fill the
    block with the first ``k`` activities. Activity ``k`` is either skipped
    (not allowed if it is pinned) or added to a way of filling the activities
    that end before it starts, which skips the ones in between, so that is not
    allowed if one of those is pinned.
    """
    days = sorted({candidate.day for candidate in block})
    slot = {day: index for index, day in enumerate(days)}
    acts = sorted(block, key=lambda c: (c.end, c.start, c.id))
    ends = [act.end for act in acts]
    zero = (0,) * len(days)
    fills = [[_Fill(Fraction(0), zero, zero, ())]]

    for k, act in enumerate(acts):
        before = bisect_right(ends, act.start, 0, k)
        options = [] if act.pinned else list(fills[k])
        if not any(other.pinned for other in acts[before:k]):
            i = slot[act.day]
            for fill in fills[before]:
                minutes = _bump(fill.minutes, i, act.minutes)
                spend = _bump(fill.spend, i, act.cost)
                if minutes[i] > limits.day_minutes:
                    continue
                if limits.day_budget is not None and spend[i] > limits.day_budget:
                    continue
                if sum(spend) > limits.budget:
                    continue
                options.append(
                    _Fill(fill.score + act.score, minutes, spend, fill.chosen + (act,))
                )
        fills.append(_prune(options))
    return fills[-1]


def _check_pins(candidates, limits):
    """Say which pin is the problem, before the search finds nothing."""
    pins = sorted((c for c in candidates if c.pinned), key=lambda c: (c.start, c.id))
    for index, a in enumerate(pins):
        for b in pins[index + 1:]:
            if _overlaps(a, b):
                raise PlanError(
                    f'“{a.name}” and “{b.name}” are both pinned, but they '
                    f'overlap. Unpin one of them.'
                )

    minutes = defaultdict(int)
    spend = defaultdict(int)
    for pin in pins:
        minutes[pin.day] += pin.minutes
        spend[pin.day] += pin.cost
    for day in sorted(minutes):
        if minutes[day] > limits.day_minutes:
            raise PlanError(
                f'The pinned activities on {format_day(day)} take '
                f'{format_hours(minutes[day])}, more than the '
                f'{format_hours(limits.day_minutes)} allowed in a day.'
            )
        if limits.day_budget is not None and spend[day] > limits.day_budget:
            raise PlanError(
                f'The pinned activities on {format_day(day)} cost '
                f'{format_money(spend[day], limits.currency)}, more than the '
                f'daily cap of {format_money(limits.day_budget, limits.currency)}.'
            )
    total = sum(pin.cost for pin in pins)
    if total > limits.budget:
        raise PlanError(
            f'The pinned activities cost {format_money(total, limits.currency)}, '
            f'more than the {format_money(limits.budget, limits.currency)} '
            f'budget for activities.'
        )


def choose(candidates, limits):
    """The highest-scoring set of candidates that respects every limit.

    Ties go to the cheaper set. Raises PlanError when the pinned activities
    cannot all fit.
    """
    _check_pins(candidates, limits)

    front = [(0, Fraction(0), ())]
    for block in _blocks(candidates):
        options = _pareto([
            (fill.cost, fill.score, fill.chosen)
            for fill in _fill_block(block, limits)
        ])
        front = _pareto([
            (cost + more, score + extra, chosen + picked)
            for cost, score, chosen in front
            for more, extra, picked in options
            if cost + more <= limits.budget
        ])
        if not front:  # _check_pins should have caught this already
            raise PlanError('The pinned activities do not fit together.')

    _, _, chosen = front[-1]
    return tuple(sorted(chosen, key=lambda c: (c.start, c.id)))


# ---- Explaining ------------------------------------------------------------

def _included_reason(candidate):
    scored = (
        f'Group score {float(candidate.score):.1f} from {_votes(candidate.votes)}'
        if candidate.votes else ''
    )
    if candidate.pinned:
        return f'Pinned by the organizer. {scored}.' if scored else 'Pinned by the organizer.'
    return f'{scored}, and it fits the day and the budget.'


def _excluded_reason(candidate, chosen, day_minutes, day_spend, total, limits):
    money = limits.currency
    clashes = [other for other in chosen if _overlaps(other, candidate)]
    if clashes:
        pinned = [other for other in clashes if other.pinned]
        if pinned:
            return (
                f'Overlaps {_quoted(pinned)} ({_clock(pinned[0])}), which the '
                f'organizer pinned.'
            )
        if len(clashes) == 1:
            other = clashes[0]
            return (
                f'Overlaps “{other.name}” ({_clock(other)}), which is in the plan '
                f'with a group score of {float(other.score):.1f} '
                f'(this one: {float(candidate.score):.1f}).'
            )
        together = sum(other.score for other in clashes)
        return (
            f'Overlaps {_quoted(clashes)}, which are in the plan with a combined '
            f'group score of {float(together):.1f} '
            f'(this one: {float(candidate.score):.1f}).'
        )

    if candidate.minutes > limits.day_minutes:
        return (
            f'Takes {format_hours(candidate.minutes)}, longer than the '
            f'{format_hours(limits.day_minutes)} of plans allowed in a day.'
        )
    if day_minutes[candidate.day] + candidate.minutes > limits.day_minutes:
        return (
            f'{format_day(candidate.day)} is full: it would bring the day to '
            f'{format_hours(day_minutes[candidate.day] + candidate.minutes)} of '
            f'plans, over the {format_hours(limits.day_minutes)} limit.'
        )
    if limits.day_budget is not None:
        if candidate.cost > limits.day_budget:
            return (
                f'Costs {format_money(candidate.cost, money)}, more than the '
                f'daily cap of {format_money(limits.day_budget, money)}.'
            )
        if day_spend[candidate.day] + candidate.cost > limits.day_budget:
            return (
                f'It would bring spending on {format_day(candidate.day)} to '
                f'{format_money(day_spend[candidate.day] + candidate.cost, money)}, '
                f'over the daily cap of {format_money(limits.day_budget, money)}.'
            )
    if candidate.cost > limits.budget:
        return (
            f'Costs {format_money(candidate.cost, money)} on its own, more than '
            f'the {format_money(limits.budget, money)} budget for activities.'
        )
    if total + candidate.cost > limits.budget:
        return (
            f'It would bring the total to '
            f'{format_money(total + candidate.cost, money)}, over the '
            f'{format_money(limits.budget, money)} budget for activities.'
        )
    # Unreachable while every score is positive: an optimal plan has no room
    # left for any activity it skipped. Kept as a safe answer all the same.
    return 'The plan scores higher without it.'


def explain(candidates, chosen, limits):
    """Why each candidate is in the chosen plan or out of it (FR-22)."""
    picked = {candidate.id for candidate in chosen}
    day_minutes = defaultdict(int)
    day_spend = defaultdict(int)
    for candidate in chosen:
        day_minutes[candidate.day] += candidate.minutes
        day_spend[candidate.day] += candidate.cost
    total = sum(candidate.cost for candidate in chosen)
    return {
        candidate.id: (
            _included_reason(candidate)
            if candidate.id in picked
            else _excluded_reason(
                candidate, chosen, day_minutes, day_spend, total, limits,
            )
        )
        for candidate in candidates
    }
