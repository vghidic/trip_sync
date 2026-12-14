from django.apps import AppConfig


class PlannerConfig(AppConfig):
    """The itinerary window and the algorithm that fills it (FR-19 to FR-22, FR-25).

    Kept in its own app so it adds to the trips/web code without changing it:
    it reads the trip's votes and writes the result into the existing
    ``Itinerary`` and ``ItineraryItem`` models.
    """

    default_auto_field = 'django.db.models.BigAutoField'
    name = 'planner'
    verbose_name = 'Itinerary planner'
