"""Community DRF routes under /api/v1/community/."""
from django.urls import path
from . import api_views

app_name = "community_api"
urlpatterns = [
    path("threads/", api_views.thread_list, name="thread-list"),
    path("threads/<int:pk>/", api_views.thread_detail, name="thread-detail"),
    path("threads/<int:pk>/replies/", api_views.thread_replies, name="thread-replies"),
    path("threads/<int:pk>/like/", api_views.thread_like, name="thread-like"),
]
