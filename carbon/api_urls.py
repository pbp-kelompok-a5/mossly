from django.urls import path

from . import api_views

app_name = 'carbon_api'

urlpatterns = [
    path('modes/', api_views.mode_list, name='mode-list'),
    path('trips/', api_views.trip_list, name='trip-list'),
    path('trips/<int:pk>/', api_views.trip_detail, name='trip-detail'),
    path('geocode/', api_views.geocode, name='geocode'),
    path('reverse/', api_views.reverse_geocode, name='reverse'),
    path('route/', api_views.route_preview, name='route-preview'),
]
