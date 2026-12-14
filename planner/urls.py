from django.urls import path

from . import views

app_name = 'planner'

urlpatterns = [
    path('trips/<slug:slug>/itinerary/plan/', views.itinerary_window, name='itinerary'),
]
