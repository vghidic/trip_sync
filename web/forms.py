"""Account forms: creating an account (FR-01) and signing in (FR-02).

People sign in with their email. The email doubles as the username, which is
how the seeded demo users are stored as well.
"""

from decimal import Decimal, InvalidOperation

from django import forms
from django.contrib.auth import authenticate, get_user_model
from django.contrib.auth.password_validation import validate_password
from django.utils import timezone

from trips.models import (
    AccommodationProposal,
    ActivityProposal,
    ConstraintKind,
    Destination,
    ItineraryConstraint,
    ProposalStatus,
    TransferProposal,
)

from .proposal_kinds import KINDS, votable


class RegisterForm(forms.Form):
    name = forms.CharField(max_length=150)
    email = forms.EmailField()
    password = forms.CharField(strip=False, widget=forms.PasswordInput)

    def clean_email(self):
        email = self.cleaned_data['email'].strip().lower()
        User = get_user_model()
        if User.objects.filter(email__iexact=email).exists() or \
                User.objects.filter(username__iexact=email).exists():
            raise forms.ValidationError(
                'An account with this email already exists. Sign in instead.'
            )
        return email

    def clean(self):
        cleaned = super().clean()
        password = cleaned.get('password')
        if password:
            first, _, last = cleaned.get('name', '').strip().partition(' ')
            candidate = get_user_model()(
                username=cleaned.get('email', ''),
                email=cleaned.get('email', ''),
                first_name=first,
                last_name=last,
            )
            try:
                validate_password(password, candidate)
            except forms.ValidationError as error:
                self.add_error('password', error)
        return cleaned

    def save(self):
        first, _, last = self.cleaned_data['name'].strip().partition(' ')
        email = self.cleaned_data['email']
        return get_user_model().objects.create_user(
            username=email,
            email=email,
            password=self.cleaned_data['password'],
            first_name=first,
            last_name=last.strip(),
        )


class LoginForm(forms.Form):
    email = forms.EmailField()
    password = forms.CharField(strip=False, widget=forms.PasswordInput)

    error_messages = {
        'invalid_login': 'That email and password don’t match an account.',
        'inactive': 'This account has been disabled.',
    }

    def __init__(self, request=None, *args, **kwargs):
        self.request = request
        self.user = None
        super().__init__(*args, **kwargs)

    def clean(self):
        cleaned = super().clean()
        email = cleaned.get('email')
        password = cleaned.get('password')
        if email and password:
            User = get_user_model()
            account = User.objects.filter(email__iexact=email).first()
            username = account.get_username() if account else email
            self.user = authenticate(
                self.request, username=username, password=password,
            )
            if self.user is None:
                if account is not None and not account.is_active:
                    raise forms.ValidationError(self.error_messages['inactive'])
                raise forms.ValidationError(self.error_messages['invalid_login'])
        return cleaned


# ---- Creating a trip (FR-03, FR-04, FR-05) ----------------------------------
#
# The flow has one form per step. Each step is validated on its own and kept in
# the session; the trip is only written to the database after the last step,
# because dates and budget are required columns on Trip.

TRIP_CURRENCIES = ['RON', 'EUR', 'USD']
MAX_TRIP_DAYS = 60
MAX_BUDGET = Decimal('9999999999.99')  # what Trip.budget_per_person can hold


class TripBasicsForm(forms.Form):
    """Step 1 (FR-03): the name is required, the description is optional."""

    name = forms.CharField(
        max_length=200,
        error_messages={
            'required': 'Give the trip a name.',
            'max_length': 'Keep the name under 200 characters.',
        },
    )
    description = forms.CharField(required=False, widget=forms.Textarea)
    # An optional destination proposal from the organizer (FR-10).
    city = forms.CharField(required=False, max_length=100)
    country = forms.CharField(required=False, max_length=100)

    def clean(self):
        cleaned = super().clean()
        city, country = cleaned.get('city'), cleaned.get('country')
        if city and not country:
            self.add_error('country', 'Add the country as well.')
        if country and not city:
            self.add_error('city', 'Add the city as well.')
        return cleaned


class TripDatesForm(forms.Form):
    """Step 2 (FR-04): the dates, from which the length of the trip follows."""

    start = forms.DateField(error_messages={
        'required': 'Pick the day you leave.',
        'invalid': 'Enter a valid date.',
    })
    end = forms.DateField(error_messages={
        'required': 'Pick the day you come back.',
        'invalid': 'Enter a valid date.',
    })

    def clean_start(self):
        start = self.cleaned_data['start']
        if start < timezone.localdate():
            raise forms.ValidationError('The trip can’t start in the past.')
        return start

    def clean(self):
        cleaned = super().clean()
        start, end = cleaned.get('start'), cleaned.get('end')
        if start and end:
            if end < start:
                self.add_error('end', 'You can’t come back before you leave.')
            elif (end - start).days + 1 > MAX_TRIP_DAYS:
                self.add_error('end', f'A trip can last at most {MAX_TRIP_DAYS} days.')
        return cleaned


class TripBudgetForm(forms.Form):
    """Step 3 (FR-05): the total budget, its currency and how many people share it."""

    budget = forms.CharField(error_messages={'required': 'Set a budget for the trip.'})
    currency = forms.ChoiceField(
        choices=[(code, code) for code in TRIP_CURRENCIES],
        error_messages={'invalid_choice': 'Pick one of the listed currencies.'},
    )
    group_size = forms.IntegerField(
        min_value=1,
        max_value=50,
        error_messages={
            'required': 'How many people are going?',
            'invalid': 'Enter a whole number.',
            'min_value': 'At least one person goes: you.',
            'max_value': 'Groups are capped at 50 people.',
        },
    )

    def clean_budget(self):
        """Accept '1500', '1 500', '1500.50' and the Romanian '1500,50'."""
        raw = self.cleaned_data['budget'].replace(' ', '').replace(' ', '')
        if ',' in raw and '.' not in raw:
            raw = raw.replace(',', '.')
        else:
            raw = raw.replace(',', '')
        try:
            amount = Decimal(raw)
        except InvalidOperation:
            raise forms.ValidationError('Enter the budget as a number, e.g. 1500.')
        if not amount.is_finite() or amount <= 0:
            raise forms.ValidationError('The budget has to be more than zero.')
        if amount.as_tuple().exponent < -2:
            raise forms.ValidationError('Use at most two decimals.')
        if amount > MAX_BUDGET:
            raise forms.ValidationError('That budget is too large.')
        return amount


class TripInviteForm(forms.Form):
    """Step 4 (FR-06): invite one person by email."""

    invite = forms.EmailField(error_messages={
        'required': 'Enter an email address.',
        'invalid': 'Enter a valid email address.',
    })

    def __init__(self, *args, trip, inviter, **kwargs):
        self.trip = trip
        self.inviter = inviter
        super().__init__(*args, **kwargs)

    def clean_invite(self):
        email = self.cleaned_data['invite'].strip().lower()
        if email == (self.inviter.email or '').lower():
            raise forms.ValidationError('That’s you, and you’re already in.')
        if self.trip.participants.filter(email__iexact=email).exists():
            raise forms.ValidationError('They’re already in the group.')
        if self.trip.invitations.filter(
            email__iexact=email, revoked_at__isnull=True, accepted_at__isnull=True,
        ).exists():
            raise forms.ValidationError('You’ve already invited them.')
        return email


class DestinationProposalForm(forms.ModelForm):
    class Meta:
        model = Destination
        fields = ['city', 'country', 'description']
        widgets = {
            'city': forms.TextInput(attrs={'class': 'input', 'maxlength': 100}),
            'country': forms.TextInput(attrs={'class': 'input', 'maxlength': 100}),
            'description': forms.Textarea(attrs={'class': 'textarea'}),
        }

    def __init__(self, *args, trip, proposed_by, **kwargs):
        super().__init__(*args, **kwargs)
        self.instance.trip = trip
        self.instance.created_by = proposed_by


class ActivityProposalForm(forms.ModelForm):
    start_at = forms.DateTimeField(
        input_formats=['%Y-%m-%dT%H:%M'],
        widget=forms.DateTimeInput(
            format='%Y-%m-%dT%H:%M',
            attrs={'class': 'input', 'type': 'datetime-local'},
        ),
    )

    class Meta:
        model = ActivityProposal
        fields = [
            'destination',
            'name',
            'estimated_cost',
            'duration_minutes',
            'start_at',
            'description',
        ]
        widgets = {
            'destination': forms.Select(attrs={'class': 'select'}),
            'name': forms.TextInput(attrs={'class': 'input', 'maxlength': 200}),
            'estimated_cost': forms.NumberInput(
                attrs={'class': 'input', 'min': '0', 'step': '0.01'},
            ),
            'duration_minutes': forms.NumberInput(
                attrs={'class': 'input', 'min': '1', 'step': '1'},
            ),
            'description': forms.Textarea(attrs={'class': 'textarea'}),
        }

    def __init__(self, *args, trip, proposed_by, **kwargs):
        super().__init__(*args, **kwargs)
        self.trip = trip
        self.instance.proposed_by = proposed_by
        self.fields['destination'].queryset = Destination.objects.filter(
            trip=trip,
        ).exclude(status__in=[
            ProposalStatus.REJECTED,
            ProposalStatus.REMOVED,
        ])
        self.fields['destination'].empty_label = 'Choose a destination'
        self.fields['start_at'].widget.attrs.update({
            'min': f'{trip.departure_date.isoformat()}T00:00',
            'max': f'{trip.return_date.isoformat()}T23:59',
        })

    def clean_start_at(self):
        start_at = self.cleaned_data['start_at']
        activity_date = timezone.localtime(start_at).date()
        if not self.trip.departure_date <= activity_date <= self.trip.return_date:
            raise forms.ValidationError(
                'Choose a date within the trip dates.',
            )
        return start_at


class AccommodationProposalForm(forms.ModelForm):
    class Meta:
        model = AccommodationProposal
        fields = ['name', 'address', 'estimated_cost', 'description']

    def __init__(self, *args, trip, proposed_by, **kwargs):
        super().__init__(*args, **kwargs)
        self.instance.trip = trip
        self.instance.proposed_by = proposed_by


class TransferProposalForm(forms.ModelForm):
    class Meta:
        model = TransferProposal
        fields = ['name', 'route', 'estimated_cost', 'duration_minutes', 'description']

    def __init__(self, *args, trip, proposed_by, **kwargs):
        super().__init__(*args, **kwargs)
        self.instance.trip = trip
        self.instance.proposed_by = proposed_by


PROPOSAL_FORMS = {
    'destination': DestinationProposalForm,
    'activity': ActivityProposalForm,
    'accommodation': AccommodationProposalForm,
    'transfer': TransferProposalForm,
}


class ProposalReviewForm(forms.Form):
    """The organizer's verdict on a proposal (SCRUM-17)."""

    decision = forms.ChoiceField(choices=[('approve', 'Approve'), ('reject', 'Reject')])
    reason = forms.CharField(required=False, max_length=500)

    def clean(self):
        cleaned = super().clean()
        cleaned['reason'] = (cleaned.get('reason') or '').strip()
        if cleaned.get('decision') == 'reject' and not cleaned['reason']:
            self.add_error('reason', 'Say why it’s rejected, so the group knows.')
        return cleaned


class DestinationVoteForm(forms.Form):
    destination = forms.ModelChoiceField(queryset=Destination.objects.none())
    value = forms.ChoiceField(choices=[('yes', 'Yes'), ('no', 'No')])

    def __init__(self, *args, trip, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['destination'].queryset = votable(KINDS['destination'], trip)


class ActivityRatingForm(forms.Form):
    activity = forms.ModelChoiceField(queryset=ActivityProposal.objects.none())
    score = forms.IntegerField(min_value=1, max_value=5)

    def __init__(self, *args, trip, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['activity'].queryset = votable(KINDS['activity'], trip)


class PickOneVoteForm(forms.Form):
    """A stay or a transfer: each member backs exactly one option."""

    option = forms.ModelChoiceField(queryset=Destination.objects.none())

    def __init__(self, *args, trip, kind, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['option'].queryset = votable(kind, trip)


# ---- Building the itinerary (FR-20, FR-21, R-11) ---------------------------

DAY_HOUR_CHOICES = [
    (4, 'Easy'),
    (6, 'Balanced'),
    (8, 'Full'),
    (10, 'Packed'),
]


def pinnable_activities(trip):
    """What the organizer can pin: the votable activities at the final destination."""
    if not trip.final_destination_id:
        return ActivityProposal.objects.none()
    return votable(KINDS['activity'], trip).filter(
        destination_id=trip.final_destination_id,
    ).order_by('start_at', 'pk')


def day_hour_choices(trip):
    """The fixed choices, plus the trip's own value if it was set elsewhere."""
    choices = list(DAY_HOUR_CHOICES)
    if trip.day_hours not in dict(choices):
        choices = sorted(choices + [(trip.day_hours, 'Current')])
    return choices


class ItineraryConstraintsForm(forms.Form):
    """What the build has to respect: pins, a daily cap and the hours in a day."""

    must_have = forms.ModelMultipleChoiceField(
        queryset=ActivityProposal.objects.none(),
        required=False,
        error_messages={'invalid_choice': 'Pick activities from the list.'},
    )
    day_budget = forms.CharField(required=False)
    day_hours = forms.TypedChoiceField(
        coerce=int,
        error_messages={
            'required': 'Choose how many hours of plans fit in a day.',
            'invalid_choice': 'Choose one of the listed hours.',
        },
    )

    def __init__(self, *args, trip, **kwargs):
        super().__init__(*args, **kwargs)
        self.trip = trip
        self.fields['must_have'].queryset = pinnable_activities(trip)
        self.fields['day_hours'].choices = [
            (hours, f'{hours} h') for hours, _ in day_hour_choices(trip)
        ]

    def clean_day_budget(self):
        """Blank means no daily cap; '150', '1 500' and '150,50' are accepted."""
        raw = ''.join(self.cleaned_data['day_budget'].split())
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
        if amount > MAX_BUDGET:
            raise forms.ValidationError('That daily cap is too large.')
        return amount

    def save(self, user):
        """Store the choices as the trip's constraints (the notes stay as they are)."""
        trip = self.trip
        trip.day_hours = self.cleaned_data['day_hours']
        trip.save(update_fields=['day_hours', 'updated_at'])

        pinned = list(self.cleaned_data['must_have'])
        constraints = trip.itinerary_constraints
        constraints.filter(kind=ConstraintKind.MUST_INCLUDE).exclude(
            activity__in=pinned,
        ).delete()
        for activity in pinned:
            ItineraryConstraint.objects.update_or_create(
                trip=trip,
                kind=ConstraintKind.MUST_INCLUDE,
                activity=activity,
                defaults={'is_active': True},
                create_defaults={
                    'created_by': user,
                    'title': f'Always include {activity.name}'[:200],
                },
            )

        day_budget = self.cleaned_data['day_budget']
        if day_budget is None:
            constraints.filter(kind=ConstraintKind.DAILY_BUDGET).delete()
        else:
            title = f'Spend at most {day_budget} {trip.currency} a day'
            ItineraryConstraint.objects.update_or_create(
                trip=trip,
                kind=ConstraintKind.DAILY_BUDGET,
                defaults={'amount': day_budget, 'title': title, 'is_active': True},
                create_defaults={
                    'amount': day_budget,
                    'title': title,
                    'created_by': user,
                },
            )
