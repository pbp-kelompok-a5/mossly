"""View DRF modul Sustainable Habit & Goal Tracker.

Autentikasi dan permission default (token + session, wajib login) diatur di
settings.py.
"""
from django.core.exceptions import ValidationError as DjangoValidationError
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.decorators import api_view
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from . import services
from .serializers import (
    HabitSerializer, HabitWriteSerializer, GoalSerializer, GoalDetailSerializer,
    GoalChecklistItemSerializer, GoalProgressSerializer, GoalWriteSerializer,
)
from .models import Goal, GoalChecklistItem, Habit # Goal untuk validasi kategori

# Daftar habit + ringkasan habit hari ini, atau buat habit baru
@api_view(["GET", "POST"])
def habit_list(request):
    """GET /api/v1/habits/ — daftar habit milik pengguna + ringkasan hari ini.
    POST /api/v1/habits/ — buat habit baru.
    """
    if request.method == "POST":
        serializer = HabitWriteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)  # gagal → 400 berisi pesan per field
        habit = serializer.save(user=request.user)
        return Response(_habit_payload(habit), status=status.HTTP_201_CREATED)

    today = services.local_today()
    habits = list(request.user.habits.all())
    checkins = services.checkins_by_habit(habits)
    scheduled, done = services.day_counts(habits, checkins, today)
    serializer = HabitSerializer(
        habits, many=True, context={"today": today, "checkins": checkins}
    )
    return Response({
        "date": today.isoformat(),
        "scheduled_today": scheduled,
        "done_today": done,
        "habits": serializer.data,
    })



def _habit_payload(habit):
    """Satu habit dengan bentuk yang sama seperti satu baris di GET habits/.

    Check-in dimuat ulang dari database, jadi status dan streak sudah
    mencerminkan perubahan terakhir (check-in atau undo).
    """
    context = {
        "today": services.local_today(),
        "checkins": services.checkins_by_habit([habit]),
    }
    return HabitSerializer(habit, context=context).data


def _habit_detail_payload(habit):
    """Satu habit + statistik bulan berjalan, sama dengan halaman detail di web."""
    today = services.local_today()
    checkins = services.checkins_by_habit([habit])
    data = HabitSerializer(habit, context={"today": today, "checkins": checkins}).data
    stats = services.habit_month_stats(habit, checkins[habit.pk], today.year, today.month, today)
    data["month_stats"] = {
        "month": today.strftime("%Y-%m"),
        "done": stats["done"],
        "scheduled": stats["scheduled"],
        "rate": stats["rate"],  
        "longest": stats["longest"],
    }
    return data


# Detail habit: lihat, ubah sebagian, atau hapus
@api_view(["GET", "PATCH", "DELETE"])
def habit_detail(request, pk):
    """GET/PATCH/DELETE /api/v1/habits/<id>/ — detail, ubah, atau hapus habit."""
    habit = get_object_or_404(Habit, pk=pk, user=request.user)
    if request.method == "DELETE":
        # Check-in ikut terhapus; event milestone di Dashboard tetap (SET_NULL).
        habit.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
    if request.method == "PATCH":
        # partial=True: field yang tidak dikirim tidak berubah, {} pun boleh.
        serializer = HabitWriteSerializer(habit, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
    return Response(_habit_detail_payload(habit))


# Check-in hari ini + milestone streak yang baru tercapai
@api_view(["POST"])
def habit_check_in(request, pk):
    """POST /api/v1/habits/<id>/check-in/ — check-in untuk hari ini."""
    habit = get_object_or_404(Habit, pk=pk, user=request.user)
    try:
        events = services.check_in(habit)
    except DjangoValidationError as error:
        # ValidationError milik Django tidak dikenali DRF (akan jadi 500),
        # jadi diubah menjadi 400 dengan pesan dari services.py.
        raise ValidationError({"detail": error.messages[0]})
    days = sorted(event.milestone_days for event in events)
    return Response({
        "habit": _habit_payload(habit),
        "milestones": [{"days": d} for d in days],
    })


# Batalkan check-in hari ini
@api_view(["POST"])
def habit_undo_check_in(request, pk):
    """POST /api/v1/habits/<id>/undo/ — hapus check-in hari ini (aman diulang)."""
    habit = get_object_or_404(Habit, pk=pk, user=request.user)
    services.undo_check_in(habit)
    return Response({"habit": _habit_payload(habit)})

# Daftar goal + progres dan status terbaru, atau buat goal baru
@api_view(["GET", "POST"])
def goal_list(request):
    """GET /api/v1/goals/?category= — daftar goal milik pengguna.
    POST /api/v1/goals/ — buat goal baru beserta checklist-nya.
    """
    if request.method == "POST":
        serializer = GoalWriteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)  # gagal → 400 berisi pesan per field
        goal = serializer.save(user=request.user)
        # Sama dengan goal_create di web: sesuaikan status setelah disimpan.
        services.refresh_goal_after_edit(goal)
        goal = Goal.objects.prefetch_related("checklist_items", "progress_logs").get(pk=goal.pk)
        data = GoalSerializer(goal, context={"today": services.local_today()}).data
        return Response(data, status=status.HTTP_201_CREATED)

    today = services.local_today()
    category = request.query_params.get("category", "")
    if category and category not in Goal.Category.values:
        # Pesan sama dengan GoalForm, DRF menjawab sebagai 400.
        raise ValidationError({"category": ["Pilihan kategori tidak valid."]})

    # Menandai goal lewat deadline
    services.expire_overdue_goals(request.user.goals.all(), today)
    goals = request.user.goals.prefetch_related("checklist_items", "progress_logs")
    if category:
        goals = goals.filter(category=category)
    serializer = GoalSerializer(goals, many=True, context={"today": today})
    return Response(serializer.data)


# Detail goal + semua log progres
@api_view(["GET"])
def goal_detail(request, pk):
    """GET /api/v1/goals/<id>/ — detail goal beserta log progresnya."""
    today = services.local_today()
    # Sama dengan goal_detail di web: tandai dulu kalau sudah lewat deadline.
    services.expire_overdue_goals(Goal.objects.filter(pk=pk, user=request.user), today)
    goal = get_object_or_404(
        Goal.objects.prefetch_related("checklist_items", "progress_logs"),
        pk=pk,
        user=request.user,
    )
    return Response(GoalDetailSerializer(goal, context={"today": today}).data)


# Catat progres goal + tanda kalau target baru tercapai
@api_view(["POST"])
def goal_log_progress(request, pk):
    """POST /api/v1/goals/<id>/progress/ — tambah satu log progres."""
    goal = get_object_or_404(Goal, pk=pk, user=request.user)
    serializer = GoalProgressSerializer(data=request.data, context={"goal": goal})
    serializer.is_valid(raise_exception=True)  # gagal → 400 berisi pesan per field
    try:
        # menandai lewat deadline, menyimpan log,
        # dan membuat event "goal selesai" untuk Dashboard bila target tercapai.
        event = services.log_goal_progress(
            goal, serializer.validated_data["amount"], serializer.validated_data.get("note", "")
        )
    except DjangoValidationError as error:
        # Goal sudah selesai / lewat deadline → 400 dengan pesan dari services.py.
        raise ValidationError({"detail": error.messages[0]})
    goal = Goal.objects.prefetch_related("checklist_items", "progress_logs").get(pk=goal.pk)
    return Response(
        {
            "goal": GoalDetailSerializer(goal, context={"today": services.local_today()}).data,
            "goal_completed": event is not None,
        },
        status=status.HTTP_201_CREATED,
    )


# Centang / batal centang satu item checklist
@api_view(["POST"])
def goal_checklist_toggle(request, pk, item_id):
    """POST /api/v1/goals/<id>/checklist/<item_id>/toggle/ — balik status item."""
    # Item harus milik goal di URL, dan goal-nya milik pengguna
    item = get_object_or_404(
        GoalChecklistItem, pk=item_id, goal__pk=pk, goal__user=request.user
    )
    # Mengisi atau mengosongkan done_at; checklist tidak mengubah status goal
    services.toggle_checklist_item(item)
    return Response(GoalChecklistItemSerializer(item).data)
