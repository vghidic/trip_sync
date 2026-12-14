from decimal import Decimal

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from trips.models import ActivityProposal, Trip


class ItineraryPlan(models.Model):
    """How the organizer wants the itinerary generated, and why the last run
    left each activity out.

    The chosen activities themselves are saved in ``trips.Itinerary`` and
    ``trips.ItineraryItem``, with the reason each one is in.
    """

    trip = models.OneToOneField(
        Trip,
        on_delete=models.CASCADE,
        related_name='itinerary_plan',
    )
    # R-11: hours of activities allowed in one day.
    day_hours = models.PositiveSmallIntegerField(
        default=8,
        validators=[MinValueValidator(1), MaxValueValidator(24)],
    )
    # FR-21: the most the chosen activities may cost on any one day, if set.
    daily_budget = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal('0.01'))],
    )
    # FR-21: activities that go in whatever they scored, as long as they fit.
    pinned = models.ManyToManyField(
        ActivityProposal,
        blank=True,
        related_name='pinned_in_plans',
    )
    generated_at = models.DateTimeField(null=True, blank=True)
    generated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='generated_itinerary_plans',
    )
    # FR-22: one entry per activity the last run left out:
    # {'activity': id, 'name', 'meta', 'score', 'reason'}. A snapshot, since
    # scores can still change after the run.
    excluded = models.JSONField(default=list, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f'Itinerary plan for {self.trip}'
