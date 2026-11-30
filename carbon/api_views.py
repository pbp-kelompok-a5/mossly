"""Endpoint DRF Carbon untuk klien Flutter."""

from collections.abc import Mapping

from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.paginator import EmptyPage, Paginator
from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.decorators import api_view
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.response import Response

from . import views
from .forms import TripForm
from .models import TransportMode
from .services import GeoapifyError, get_primary_mode
from .serializers import (
    TransportModeSerializer, TripDetailSerializer, TripHistoryQuerySerializer, TripHistorySerializer,
)
from .views import _filter_trips, _summary, _user_trips


SORT_ORDERS = {
    'newest': ('-traveled_at', '-pk'),
    'oldest': ('traveled_at', 'pk'),
    'distance': ('-distance_km', '-traveled_at', '-pk'),
    'emission': ('-emission_kg', '-traveled_at', '-pk'),
}
PAGE_SIZE = 20


@api_view(['GET'])
def mode_list(request):
    modes = TransportMode.objects.filter(is_active=True).order_by('id')
    preferred = get_primary_mode(request.user)
    return Response({
        'modes': TransportModeSerializer(modes, many=True).data,
        'preferred_mode': preferred.code if preferred else None,
    })


@api_view(['GET', 'POST'])
def trip_list(request):
    if request.method == 'POST':
        return _write_trip(request)

    query = TripHistoryQuerySerializer(data=request.query_params)
    query.is_valid(raise_exception=True)
    filters = query.validated_data

    trips = _filter_trips(_user_trips(request.user), filters['mode'])
    trips = trips.defer('route_geometry', 'legacy_calculation')
    # Gunakan perhitungan yang sama dengan halaman web, sebelum pagination.
    totals = _summary(trips)
    paginator = Paginator(trips.order_by(*SORT_ORDERS[filters['sort']]), PAGE_SIZE)
    try:
        page = paginator.page(filters['page'])
    except EmptyPage as error:
        raise NotFound('Halaman riwayat tidak ditemukan.') from error

    return Response({
        'trips': TripHistorySerializer(page.object_list, many=True).data,
        'summary': {
            'total_trips': totals['total_trips'],
            'total_distance_km': float(totals['total_distance_km']),
            'total_co2e_kg': float(totals['total_co2e_kg']),
        },
        'pagination': {
            'page': page.number,
            'pages': paginator.num_pages,
            'per_page': PAGE_SIZE,
            'count': paginator.count,
            'previous_page': page.previous_page_number() if page.has_previous() else None,
            'next_page': page.next_page_number() if page.has_next() else None,
        },
        'filters': {'mode': filters['mode'], 'sort': filters['sort']},
        'emission_metric': 'CO2e',
    })


@api_view(['GET', 'PATCH', 'DELETE'])
def trip_detail(request, pk):
    trips = _user_trips(request.user)
    if request.method == 'GET':
        return Response(TripDetailSerializer(get_object_or_404(trips, pk=pk)).data)

    with transaction.atomic():
        trip = get_object_or_404(trips.select_for_update(), pk=pk)
        if request.method == 'DELETE':
            trip.delete()
            return Response(status=status.HTTP_204_NO_CONTENT)
        return _write_trip(request, trip)


def _write_trip(request, trip=None):
    if not isinstance(request.data, Mapping):
        raise ValidationError({'detail': 'Kirim data perjalanan sebagai objek JSON.'})
    form = TripForm(instance=trip, user=request.user)
    values = {name: form.initial.get(name) for name in form.fields} if trip else {}
    for name in form.fields:
        if name not in request.data:
            continue
        value = request.data[name]
        if value is not None and type(value) not in (str, int, float):
            raise ValidationError({name: ['Nilai tidak valid.']})
        values[name] = value

    form = TripForm(values, instance=trip, user=request.user)
    if not form.is_valid():
        raise ValidationError({name: list(errors) for name, errors in form.errors.items()})

    is_new = trip is None
    trip = form.save(commit=False)
    trip.user = request.user
    try:
        views.prepare_trip(form, request.user, trip)
    except GeoapifyError as error:
        return Response({'detail': str(error), 'code': error.code}, status=error.status)
    except (DjangoValidationError, ValueError) as error:
        message = ' '.join(error.messages) if isinstance(error, DjangoValidationError) else str(error)
        raise ValidationError({'detail': message}) from error

    trip.save()
    return Response(
        TripDetailSerializer(trip).data,
        status=status.HTTP_201_CREATED if is_new else status.HTTP_200_OK,
    )


@api_view(['GET'])
def geocode(request):
    return views.api_geocode(request)


@api_view(['GET'])
def reverse_geocode(request):
    return views.api_reverse_geocode(request)


@api_view(['GET'])
def route_preview(request):
    return views.api_route(request)
