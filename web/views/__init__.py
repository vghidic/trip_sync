"""Public view functions for the app URL configuration."""

from .accounts import login_view, logout_view, register_view
from .collaboration import (
    join,
    join_expired,
    join_welcome,
    share_expired,
    share_manage,
    share_view,
)
from .decisions import (
    choose_destination,
    close_vote,
    constraints,
    decision,
    decisions,
    itinerary_build,
    styleguide,
)
from .proposals import (
    proposal_delete,
    proposal_edit,
    proposal_review,
    proposals,
    propose,
)
from .expenses import balances, expense_new, itinerary_map, money
from .members import leave_trip, remove_member
from .trips import itinerary, new_trip, trip_overview, trips

__all__ = [
    'login_view',
    'register_view',
    'logout_view',
    'trips',
    'trip_overview',
    'itinerary',
    'new_trip',
    'styleguide',
    'decision',
    'decisions',
    'propose',
    'proposals',
    'proposal_edit',
    'proposal_delete',
    'proposal_review',
    'close_vote',
    'choose_destination',
    'constraints',
    'itinerary_build',
    'join',
    'join_expired',
    'join_welcome',
    'share_manage',
    'share_view',
    'share_expired',
    'itinerary_map',
    'money',
    'expense_new',
    'balances',
    'leave_trip',
    'remove_member',
]
