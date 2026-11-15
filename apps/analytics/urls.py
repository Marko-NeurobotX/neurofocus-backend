from django.urls import path
from rest_framework.routers import SimpleRouter

from . import views

router = SimpleRouter()
router.register("focus-sessions", views.FocusSessionViewSet, basename="focus-session")
router.register("distractions", views.DistractionViewSet, basename="distraction")

urlpatterns = [
    path("analytics/summary/", views.SummaryView.as_view(), name="analytics-summary"),
    path("analytics/exercises/<slug:exercise_id>/", views.ExerciseAnalyticsView.as_view(), name="analytics-exercise"),
    path("analytics/trend/", views.TrendView.as_view(), name="analytics-trend"),
    path("analytics/focus/", views.FocusAnalyticsView.as_view(), name="analytics-focus"),
    path("analytics/distractions/", views.DistractionAnalyticsView.as_view(), name="analytics-distractions"),
    path("analytics/programs/", views.ProgramAnalyticsView.as_view(), name="analytics-programs"),
    path("analytics/activity/", views.ActivityView.as_view(), name="analytics-activity"),
    path("analytics/overview/", views.OverviewView.as_view(), name="analytics-overview"),
    *router.urls,
]
