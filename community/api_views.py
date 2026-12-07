"""Authenticated Community API shared by Flutter and the existing web models."""
from django.core.cache import cache
from django.core.paginator import EmptyPage, Paginator
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.views.decorators.cache import never_cache
from rest_framework.decorators import api_view
from rest_framework.exceptions import NotFound, PermissionDenied, Throttled
from rest_framework.response import Response

from .models import Reply, Thread, ThreadLike
from .rate_limit import RATE_LIMITS
from .serializers import (
    LikeStateSerializer, ReplySerializer, ReplyWriteSerializer,
    ThreadFeedQuerySerializer, ThreadSerializer, ThreadWriteSerializer,
)
from .views import threads_for


def enforce_limit(request, action):
    config = RATE_LIMITS[action]
    key = f"community:rate-limit:{action}:user-{request.user.pk}"
    if cache.add(key, 1, timeout=config["window"]):
        return
    try:
        attempts = cache.incr(key)
    except ValueError:
        cache.add(key, 1, timeout=config["window"])
        attempts = 1
    if attempts > config["limit"]:
        raise Throttled(wait=config["window"])


def paginated(queryset, page_number, serializer, size):
    paginator = Paginator(queryset, size)
    try:
        page = paginator.page(page_number)
    except EmptyPage:
        raise NotFound("Halaman tidak ditemukan.")
    return {
        "results": serializer(page.object_list, many=True).data,
        "pagination": {
            "page": page.number, "total_pages": paginator.num_pages,
            "has_next": page.has_next(), "has_previous": page.has_previous(),
        },
    }


def serialized_thread(user, pk):
    return ThreadSerializer(get_object_or_404(threads_for(user), pk=pk)).data


@never_cache
@api_view(["GET", "POST"])
def thread_list(request):
    if request.method == "POST":
        enforce_limit(request, "thread_write")
        serializer = ThreadWriteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        thread = serializer.save(author=request.user)
        return Response(serialized_thread(request.user, thread.pk), status=201)

    query = ThreadFeedQuerySerializer(data=request.query_params)
    query.is_valid(raise_exception=True)
    filters = query.validated_data
    threads = threads_for(request.user)
    if filters["category"]:
        threads = threads.filter(category=filters["category"])
    if filters["author"]:
        threads = threads.filter(author__username__icontains=filters["author"])
    data = paginated(threads, filters["page"], ThreadSerializer, 8)
    return Response({"category": filters["category"], **data})


@never_cache
@api_view(["GET", "PATCH", "DELETE"])
def thread_detail(request, pk):
    if request.method == "GET":
        return Response(serialized_thread(request.user, pk))
    enforce_limit(request, "delete" if request.method == "DELETE" else "thread_write")
    with transaction.atomic():
        thread = get_object_or_404(Thread.objects.select_for_update(), pk=pk)
        if thread.author_id != request.user.pk:
            raise PermissionDenied("Hanya pemilik yang dapat mengelola cerita ini.")
        if request.method == "DELETE":
            thread.delete()
            return Response(status=204)
        if thread.is_auto_post:
            raise PermissionDenied("Isi pencapaian otomatis tidak dapat diedit.")
        serializer = ThreadWriteSerializer(thread, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serialized_thread(request.user, pk))


@never_cache
@api_view(["GET", "POST"])
def thread_replies(request, pk):
    if request.method == "POST":
        enforce_limit(request, "reply")
        serializer = ReplyWriteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        with transaction.atomic():
            thread = get_object_or_404(Thread.objects.select_for_update(), pk=pk)
            reply = serializer.save(author=request.user, thread=thread)
            return Response(ReplySerializer(reply).data, status=201)
    get_object_or_404(Thread, pk=pk)
    query = ThreadFeedQuerySerializer(data=request.query_params)
    query.is_valid(raise_exception=True)
    replies = Reply.objects.filter(thread_id=pk).select_related(
        "author", "author__profile"
    ).order_by("created_at", "pk")
    return Response(paginated(replies, query.validated_data["page"], ReplySerializer, 20))


@never_cache
@api_view(["POST"])
def thread_like(request, pk):
    enforce_limit(request, "like")
    serializer = LikeStateSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    with transaction.atomic():
        thread = get_object_or_404(Thread.objects.select_for_update(), pk=pk)
        if serializer.validated_data["is_liked"]:
            ThreadLike.objects.get_or_create(thread=thread, user=request.user)
        else:
            ThreadLike.objects.filter(thread=thread, user=request.user).delete()
        return Response(serialized_thread(request.user, pk))
