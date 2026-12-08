"""Endpoint DRF modul Sustainable Habit & Goal Tracker. Terpasang di /api/v1/habits/ dan /api/v1/goals/"""
from django.urls import path
from . import api_views

app_name = "habits_api"
urlpatterns = [
    path("habits/", api_views.habit_list, name="habit-list"),
    path("habits/<int:pk>/", api_views.habit_detail, name="habit-detail"),
    path("habits/<int:pk>/check-in/", api_views.habit_check_in, name="habit-check-in"),
    path("habits/<int:pk>/undo/", api_views.habit_undo_check_in, name="habit-undo"),
    path("goals/", api_views.goal_list, name="goal-list"),
    path("goals/<int:pk>/", api_views.goal_detail, name="goal-detail"),
    path("goals/<int:pk>/progress/", api_views.goal_log_progress, name="goal-progress"),
    path(
        "goals/<int:pk>/checklist/<int:item_id>/toggle/",
        api_views.goal_checklist_toggle,
        name="goal-checklist-toggle",
    ),
]
