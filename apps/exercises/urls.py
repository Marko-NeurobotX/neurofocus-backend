from django.urls import path
from rest_framework.routers import SimpleRouter

from .views import ExerciseListView, ExerciseResultViewSet, ProgramRunViewSet

router = SimpleRouter(trailing_slash=True)
router.register("exercise-results", ExerciseResultViewSet, basename="exercise-result")
router.register("program-runs", ProgramRunViewSet, basename="program-run")

urlpatterns = [path("exercises/", ExerciseListView.as_view(), name="exercise-list"), *router.urls]
