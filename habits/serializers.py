"""Serializer DRF modul Sustainable Habit & Goal Tracker."""
from decimal import Decimal

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.utils.html import strip_tags
from rest_framework import serializers

from . import services
from .display import ICON_TINTS
from .forms import CHECKLIST_LABEL_MAX, MAX_CHECKLIST_ITEMS
from .models import Habit, Goal, GoalChecklistItem, GoalProgressLog

ALL_WEEKDAYS = list(range(7))  # 0 = Senin


class HabitSerializer(serializers.ModelSerializer):
    """Satu habit beserta status hari ini dan streak-nya.

    Field yang dihitung (status dan streak) tidak disimpan di database, jadi
    dihitung lewat services.py. View wajib mengirim context:
    - "today": tanggal lokal hari ini
    - "checkins": {habit_id: set(tanggal check-in)} dari services.checkins_by_habit
    semua check-in dimuat sekali, bukan satu query per habit.
    """

    is_scheduled_today = serializers.SerializerMethodField()
    is_done_today = serializers.SerializerMethodField()
    current_streak = serializers.SerializerMethodField()
    longest_streak = serializers.SerializerMethodField()
    next_milestone = serializers.SerializerMethodField()

    class Meta:
        model = Habit
        fields = [
            "id", "name", "icon", "tint", "time_of_day",
            "frequency_type", "weekdays", "start_date",
            "is_scheduled_today", "is_done_today",
            "current_streak", "longest_streak", "next_milestone",
        ]

    def _dates(self, habit):
        return self.context["checkins"].get(habit.pk, set())

    def get_is_scheduled_today(self, habit):
        return services.is_scheduled(habit, self.context["today"])

    def get_is_done_today(self, habit):
        return self.context["today"] in self._dates(habit)

    def get_current_streak(self, habit):
        return services.current_streak(habit, self._dates(habit), self.context["today"])

    def get_longest_streak(self, habit):
        return services.longest_streak(habit, self._dates(habit), self.context["today"])

    def get_next_milestone(self, habit):
        return services.next_milestone(self.get_current_streak(habit))


class HabitWriteSerializer(serializers.ModelSerializer):
    """Input untuk membuat (dan nanti mengubah) habit.

    Aturan dan pesan error sama dengan HabitForm di web. tint, frequency_type,
    dan start_date tidak diterima dari aplikasi karena dihitung server.
    Balasan ke aplikasi memakai HabitSerializer, bukan serializer ini.
    """

    # Daftar angka hari 0-6; hari ganda dirapikan karena hasilnya berupa set.
    weekdays = serializers.MultipleChoiceField(
        choices=ALL_WEEKDAYS,
        allow_empty=False,
        error_messages={
            "required": "Pilih minimal satu hari.",
            "null": "Pilih minimal satu hari.",
            "empty": "Pilih minimal satu hari.",
            "not_a_list": "Pilihan hari tidak valid.",
            "invalid_choice": "Pilihan hari tidak valid.",
        },
    )

    class Meta:
        model = Habit
        fields = ["name", "icon", "time_of_day", "weekdays"]
        extra_kwargs = {
            "name": {"error_messages": {
                "required": "Nama habit wajib diisi.",
                "blank": "Nama habit wajib diisi.",
                "null": "Nama habit wajib diisi.",
                "max_length": "Nama habit maksimal 80 karakter.",
            }},
            # Di model keduanya punya default, tapi di form web wajib dipilih.
            "icon": {"required": True, "error_messages": {
                "required": "Pilih satu ikon.",
                "null": "Pilih satu ikon.",
                "invalid_choice": "Pilihan ikon tidak valid.",
            }},
            "time_of_day": {"required": True, "error_messages": {
                "required": "Pilih waktu check-in.",
                "null": "Pilih waktu check-in.",
                "invalid_choice": "Pilihan waktu tidak valid.",
            }},
        }

    def validate_name(self, value):
        # Sama dengan HabitForm.clean_name: buang tag HTML.
        name = strip_tags(value).strip()
        if not name:
            raise serializers.ValidationError("Nama habit tidak boleh hanya berisi tag HTML.")
        return name

    def validate_weekdays(self, days):
        # Sama dengan HabitForm.clean_weekdays: ketujuh hari disimpan sebagai
        # habit harian (weekdays null), jadi "setiap hari" hanya punya satu bentuk.
        days = sorted(days)
        return None if len(days) == len(ALL_WEEKDAYS) else days

    def validate(self, attrs):
        if "weekdays" in attrs:
            attrs["frequency_type"] = (
                Habit.Frequency.DAILY if attrs["weekdays"] is None else Habit.Frequency.WEEKDAYS
            )
        if "icon" in attrs:
            # Sama dengan HabitForm.save: warna mengikuti ikon.
            attrs["tint"] = ICON_TINTS.get(attrs["icon"], Habit.Tint.MOSS_100)
        return attrs


class GoalChecklistItemSerializer(serializers.ModelSerializer):
    """Satu item checklist di dalam suatu goal."""

    class Meta:
        model = GoalChecklistItem
        fields = ["id", "label", "is_done", "done_at"]


class GoalSerializer(serializers.ModelSerializer):
    """Satu goal beserta progres, status, dan checklist-nya.

    Progres dijumlahkan dari progress_logs yang sudah di-prefetch oleh view,
    sama seperti halaman web, supaya tidak ada query per goal. Status, persen,
    dan sisa hari dihitung lewat services.py. View wajib mengirim context
    "today" (tanggal lokal hari ini).
    """

    # Desimal dikirim sebagai angka JSON (20.0)
    target_value = serializers.DecimalField(
        max_digits=8, decimal_places=2, coerce_to_string=False
    )
    status = serializers.SerializerMethodField()
    progress = serializers.SerializerMethodField()
    percent = serializers.SerializerMethodField()
    days_left = serializers.SerializerMethodField()
    is_near_deadline = serializers.SerializerMethodField()
    checklist = GoalChecklistItemSerializer(
        source="checklist_items", many=True, read_only=True
    )

    class Meta:
        model = Goal
        fields = [
            "id", "title", "category", "target_value", "unit",
            "start_date", "deadline", "status", "progress", "percent",
            "days_left", "is_near_deadline", "completed_at", "checklist",
        ]

    def _progress(self, goal):
        return sum((log.amount for log in goal.progress_logs.all()), Decimal("0"))

    def get_status(self, goal):
        return services.goal_status(goal, self._progress(goal), self.context["today"])

    def get_progress(self, goal):
        return float(self._progress(goal))

    def get_percent(self, goal):
        return services.goal_progress_percent(self._progress(goal), goal.target_value)

    def get_days_left(self, goal):
        return services.days_until(goal.deadline, self.context["today"])

    def get_is_near_deadline(self, goal):
        return services.is_near_deadline(goal, self._progress(goal), self.context["today"])


class GoalProgressLogSerializer(serializers.ModelSerializer):
    """Satu catatan progres goal."""

    amount = serializers.DecimalField(max_digits=8, decimal_places=2, coerce_to_string=False)

    class Meta:
        model = GoalProgressLog
        fields = ["id", "amount", "note", "logged_at"]


class GoalDetailSerializer(GoalSerializer):
    """Satu goal seperti di daftar, ditambah semua log progres (terbaru dulu).

    Urutan log mengikuti Meta.ordering GoalProgressLog. View wajib
    mem-prefetch "progress_logs" dan mengirim context "today".
    """

    progress_logs = GoalProgressLogSerializer(many=True, read_only=True)

    class Meta(GoalSerializer.Meta):
        fields = GoalSerializer.Meta.fields + ["progress_logs"]


class GoalProgressSerializer(serializers.ModelSerializer):
    """Input untuk mencatat progres goal.

    Aturan dan pesan error sama dengan GoalProgressForm di web. View wajib
    mengirim context "goal" supaya jumlahnya bisa dicek sesuai satuan goal.
    Serializer ini hanya memvalidasi; penyimpanan lewat services.log_goal_progress.
    """

    amount = serializers.DecimalField(
        max_digits=8,
        decimal_places=2,
        min_value=Decimal("0.01"),
        error_messages={
            "required": "Isi jumlah progres.",
            "null": "Isi jumlah progres.",
            "invalid": "Jumlah progres harus berupa angka.",
            "min_value": "Jumlah progres harus lebih dari 0.",
            "max_digits": "Jumlah progres terlalu besar.",
            "max_decimal_places": "Maksimal 2 angka di belakang koma.",
            "max_whole_digits": "Jumlah progres terlalu besar.",
            "max_string_length": "Jumlah progres terlalu besar.",
        },
    )

    class Meta:
        model = GoalProgressLog
        fields = ["amount", "note"]
        extra_kwargs = {
            "note": {"error_messages": {"max_length": "Catatan maksimal 200 karakter."}},
        }

    def validate_amount(self, amount):
        # kali/hari harus bilangan bulat.
        try:
            services.check_amount(self.context["goal"].unit, amount)
        except DjangoValidationError as error:
            raise serializers.ValidationError(error.messages[0])
        return amount


class GoalWriteSerializer(serializers.ModelSerializer):
    """Input untuk membuat goal beserta checklist-nya.

    Aturan dan pesan error sama dengan GoalForm di web. status, completed_at,
    dan field hitungan tidak diterima dari aplikasi. Balasan ke aplikasi
    memakai GoalSerializer, bukan serializer ini.
    """

    target_value = serializers.DecimalField(
        max_digits=8,
        decimal_places=2,
        min_value=Decimal("0.01"),
        error_messages={
            "required": "Target wajib diisi.",
            "null": "Target wajib diisi.",
            "invalid": "Target harus berupa angka.",
            "min_value": "Target harus lebih dari 0.",
            "max_digits": "Target terlalu besar.",
            "max_decimal_places": "Target maksimal 2 angka di belakang koma.",
            "max_whole_digits": "Target terlalu besar.",
            "max_string_length": "Target terlalu besar.",
        },
    )
    # Daftar label teks; isinya diperiksa di validate_checklist supaya pesan
    # error tetap satu daftar, bukan per nomor item.
    checklist = serializers.ListField(
        required=False,
        write_only=True,
        error_messages={
            "not_a_list": "Checklist harus berupa daftar.",
            "null": "Checklist harus berupa daftar.",
        },
    )

    class Meta:
        model = Goal
        fields = ["title", "category", "target_value", "unit", "start_date", "deadline", "checklist"]
        extra_kwargs = {
            "title": {"error_messages": {
                "required": "Nama goal wajib diisi.",
                "blank": "Nama goal wajib diisi.",
                "null": "Nama goal wajib diisi.",
                "max_length": "Nama goal maksimal 120 karakter.",
            }},
            "category": {"error_messages": {
                "required": "Pilih kategori goal.",
                "null": "Pilih kategori goal.",
                "invalid_choice": "Pilihan kategori tidak valid.",
            }},
            # Di model punya default, tapi di form web wajib dipilih.
            "unit": {"required": True, "error_messages": {
                "required": "Pilih satuan.",
                "null": "Pilih satuan.",
                "invalid_choice": "Pilihan satuan tidak valid.",
            }},
            # Opsional; kalau tidak dikirim, diisi hari ini di validate().
            "start_date": {"error_messages": {
                "null": "Tanggal tidak valid.",
                "invalid": "Tanggal tidak valid.",
            }},
            "deadline": {"error_messages": {
                "required": "Deadline wajib diisi.",
                "null": "Deadline wajib diisi.",
                "invalid": "Tanggal tidak valid.",
            }},
        }

    def validate_title(self, value):
        # Sama dengan GoalForm.clean_title: buang tag HTML.
        title = strip_tags(value).strip()
        if not title:
            raise serializers.ValidationError("Nama goal tidak boleh hanya berisi tag HTML.")
        return title

    def validate_checklist(self, labels):
        # Sama dengan GoalForm: label di-trim, label kosong dibuang.
        if not all(isinstance(label, str) for label in labels):
            raise serializers.ValidationError("Setiap item checklist harus berupa teks.")
        labels = [label.strip() for label in labels if label.strip()]
        if len(labels) > MAX_CHECKLIST_ITEMS:
            raise serializers.ValidationError(f"Checklist maksimal {MAX_CHECKLIST_ITEMS} item.")
        if any(len(label) > CHECKLIST_LABEL_MAX for label in labels):
            raise serializers.ValidationError(
                f"Setiap item checklist maksimal {CHECKLIST_LABEL_MAX} karakter."
            )
        return labels

    def validate(self, attrs):
        today = services.local_today()
        attrs.setdefault("start_date", today)
        start, deadline = attrs["start_date"], attrs["deadline"]
        errors = {}
        # Urutan sama dengan web: Goal.clean() dulu, lalu GoalForm.clean().
        if deadline < start:
            errors["deadline"] = "Deadline tidak boleh sebelum tanggal mulai."
        elif deadline < today:
            errors["deadline"] = "Deadline tidak boleh di masa lalu."
        try:
            services.check_amount(attrs["unit"], attrs["target_value"])
        except DjangoValidationError as error:
            errors["target_value"] = error.messages[0]
        if errors:
            raise serializers.ValidationError(errors)
        return attrs

    @transaction.atomic
    def create(self, validated_data):
        # Goal dan checklist tersimpan bersama, atau tidak sama sekali.
        labels = validated_data.pop("checklist", [])
        goal = super().create(validated_data)
        GoalChecklistItem.objects.bulk_create(
            GoalChecklistItem(goal=goal, label=label, position=position)
            for position, label in enumerate(labels)
        )
        return goal
