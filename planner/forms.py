from decimal import Decimal, InvalidOperation

from django import forms

from trips.models import ActivityProposal
from web.proposal_kinds import KINDS, votable

from .models import ItineraryPlan

DAY_HOUR_CHOICES = [
    (4, 'Easy'),
    (6, 'Balanced'),
    (8, 'Full'),
    (10, 'Packed'),
]
MAX_AMOUNT = Decimal('9999999999.99')  # what ItineraryPlan.daily_budget can hold


def pinnable(trip):
    """What can be pinned: the activities people can vote on, at the final destination."""
    if not trip.final_destination_id:
        return ActivityProposal.objects.none()
    return votable(KINDS['activity'], trip).filter(
        destination_id=trip.final_destination_id,
    ).order_by('start_at', 'pk')


def hour_choices(plan):
    """The fixed choices, plus the plan's own value if it was set elsewhere."""
    choices = list(DAY_HOUR_CHOICES)
    if plan.day_hours not in dict(choices):
        choices = sorted(choices + [(plan.day_hours, 'Current')])
    return choices


class PlanForm(forms.ModelForm):
    """The organizer's settings for the algorithm (FR-21, R-11)."""

    daily_budget = forms.CharField(required=False)
    day_hours = forms.TypedChoiceField(
        coerce=int,
        error_messages={
            'required': 'Choose how many hours of plans fit in a day.',
            'invalid_choice': 'Choose one of the listed hours.',
        },
    )

    class Meta:
        model = ItineraryPlan
        fields = ['pinned', 'daily_budget', 'day_hours']
        error_messages = {
            'pinned': {'invalid_choice': 'Pin activities from the list.'},
        }

    def __init__(self, *args, trip, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['pinned'].queryset = pinnable(trip)
        self.fields['pinned'].required = False
        self.fields['day_hours'].choices = [
            (hours, f'{hours} h') for hours, _ in hour_choices(self.instance)
        ]

    def clean_daily_budget(self):
        """Blank means no daily cap; '150', '1 500' and '150,50' are accepted."""
        raw = ''.join(self.cleaned_data['daily_budget'].split())
        if not raw:
            return None
        if ',' in raw and '.' not in raw:
            raw = raw.replace(',', '.')
        else:
            raw = raw.replace(',', '')
        try:
            amount = Decimal(raw)
        except InvalidOperation:
            raise forms.ValidationError('Enter the daily cap as a number, e.g. 150.')
        if not amount.is_finite() or amount <= 0:
            raise forms.ValidationError(
                'The daily cap has to be more than zero. Leave it empty for no cap.'
            )
        if amount.as_tuple().exponent < -2:
            raise forms.ValidationError('Use at most two decimals.')
        if amount > MAX_AMOUNT:
            raise forms.ValidationError('That daily cap is too large.')
        return amount
