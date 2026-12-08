"""Test endpoint DRF modul habit.

Waktu dibekukan di Senin, 26 Oktober 2026 (FrozenClockMixin from tests/helpers.py class), jadi streak,
jadwal, dan sisa hari selalu sama di mana pun test dijalankan.
"""
from datetime import timedelta
from decimal import Decimal

from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from habits.models import (
    Goal, GoalChecklistItem, GoalProgressLog, Habit, HabitCheckIn, SustainabilityEvent,
)
from habits.tests.helpers import FIXED_NOW, TODAY, FrozenClockMixin, days_ago, make_goal, make_habit, make_user


class HabitListApiTests(FrozenClockMixin, APITestCase):
    url = reverse("habits_api:habit-list")

    def setUp(self):
        super().setUp()
        self.user = make_user("tania")
        self.client.force_authenticate(user=self.user)

    def check_in(self, habit, *days_back):
        for n in days_back:
            HabitCheckIn.objects.create(habit=habit, checkin_date=days_ago(n))

    def test_requires_login(self):
        self.client.force_authenticate(user=None)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_empty_list(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.json(), {
            "date": "2026-10-26", "scheduled_today": 0, "done_today": 0, "habits": [],
        })

    def test_lists_habit_with_streak_and_today_status(self):
        habit = make_habit(self.user, icon=Habit.Icon.CUP_SODA, time_of_day=Habit.TimeOfDay.PAGI)
        self.check_in(habit, 2, 1, 0)  # kemarin lusa, kemarin, hari ini

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        data = response.json()
        self.assertEqual(data["scheduled_today"], 1)
        self.assertEqual(data["done_today"], 1)
        self.assertEqual(data["habits"], [{
            "id": habit.pk,
            "name": "Bawa tumbler",
            "icon": "cup-soda",
            "tint": habit.tint,
            "time_of_day": "pagi",
            "frequency_type": "daily",
            "weekdays": None,
            "start_date": days_ago(60).isoformat(),
            "is_scheduled_today": True,
            "is_done_today": True,
            "current_streak": 3,
            "longest_streak": 3,
            "next_milestone": 7,
        }])

    def test_unchecked_today_does_not_break_streak(self):
        habit = make_habit(self.user)
        self.check_in(habit, 2, 1)

        row = self.client.get(self.url).json()["habits"][0]

        self.assertFalse(row["is_done_today"])
        self.assertEqual(row["current_streak"], 2)

    def test_habit_not_scheduled_today_is_not_counted(self):
        # TODAY hari Senin (0); habit ini hanya hari Selasa (1).
        make_habit(self.user, frequency_type=Habit.Frequency.WEEKDAYS, weekdays=[1])
        make_habit(self.user, name="Pilah sampah")

        data = self.client.get(self.url).json()

        self.assertEqual(data["scheduled_today"], 1)
        self.assertEqual([h["is_scheduled_today"] for h in data["habits"]], [False, True])
        self.assertEqual(data["habits"][0]["weekdays"], [1])

    def test_other_users_habits_are_hidden(self):
        make_habit(make_user("orang_lain"), name="Rahasia")
        mine = make_habit(self.user)

        data = self.client.get(self.url).json()

        self.assertEqual([h["id"] for h in data["habits"]], [mine.pk])
        self.assertEqual(data["scheduled_today"], 1)


class HabitCreateApiTests(FrozenClockMixin, APITestCase):
    url = reverse("habits_api:habit-list")

    def setUp(self):
        super().setUp()
        self.user = make_user("tania")
        self.client.force_authenticate(user=self.user)

    def post(self, **fields):
        data = {"name": "Bawa tumbler", "icon": "cup-soda", "time_of_day": "pagi", "weekdays": [0, 2, 4]}
        data.update(fields)
        return self.client.post(self.url, data, format="json")

    def test_create_habit(self):
        response = self.post(weekdays=[4, 0, 2])

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        habit = Habit.objects.get(user=self.user)
        self.assertEqual(response.json(), {
            "id": habit.pk,
            "name": "Bawa tumbler",
            "icon": "cup-soda",
            "tint": "moss-200",  # dari ICON_TINTS
            "time_of_day": "pagi",
            "frequency_type": "weekdays",
            "weekdays": [0, 2, 4],  # diurutkan
            "start_date": "2026-10-26",
            "is_scheduled_today": True,  # TODAY hari Senin (0)
            "is_done_today": False,
            "current_streak": 0,
            "longest_streak": 0,
            "next_milestone": 3,
        })

    def test_all_days_become_daily(self):
        response = self.post(weekdays=[6, 5, 4, 3, 2, 1, 0])

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.json()["frequency_type"], "daily")
        self.assertIsNone(response.json()["weekdays"])

    def test_duplicate_days_are_merged(self):
        # Tujuh angka yang sama tetap satu hari, bukan "setiap hari".
        response = self.post(weekdays=[0, 0, 0, 0, 0, 0, 0])

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.json()["frequency_type"], "weekdays")
        self.assertEqual(response.json()["weekdays"], [0])

    def test_html_is_removed_from_name(self):
        response = self.post(name="<b>Bawa tumbler</b>")

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(Habit.objects.get().name, "Bawa tumbler")

    def test_name_with_only_html_is_rejected(self):
        response = self.post(name="<b></b>")

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.json(), {"name": ["Nama habit tidak boleh hanya berisi tag HTML."]})

    def test_name_too_long_is_rejected(self):
        response = self.post(name="a" * 81)

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.json(), {"name": ["Nama habit maksimal 80 karakter."]})

    def test_missing_fields_are_rejected(self):
        response = self.client.post(self.url, {}, format="json")

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.json(), {
            "name": ["Nama habit wajib diisi."],
            "icon": ["Pilih satu ikon."],
            "time_of_day": ["Pilih waktu check-in."],
            "weekdays": ["Pilih minimal satu hari."],
        })
        self.assertFalse(Habit.objects.exists())

    def test_invalid_choices_are_rejected(self):
        response = self.post(icon="bintang", time_of_day="subuh", weekdays=[0, 7])

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.json(), {
            "icon": ["Pilihan ikon tidak valid."],
            "time_of_day": ["Pilihan waktu tidak valid."],
            "weekdays": ["Pilihan hari tidak valid."],
        })

    def test_empty_weekdays_are_rejected(self):
        response = self.post(weekdays=[])

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.json(), {"weekdays": ["Pilih minimal satu hari."]})

    def test_computed_fields_cannot_be_sent(self):
        response = self.post(tint="pink-100", frequency_type="daily", start_date="2020-01-01")

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        habit = Habit.objects.get()
        self.assertEqual(habit.tint, "moss-200")
        self.assertEqual(habit.frequency_type, "weekdays")
        self.assertEqual(habit.start_date, TODAY)

    def test_requires_login(self):
        self.client.force_authenticate(user=None)

        response = self.post()

        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertFalse(Habit.objects.exists())


class HabitDetailApiTests(FrozenClockMixin, APITestCase):
    def setUp(self):
        super().setUp()
        self.user = make_user("tania")
        self.habit = make_habit(self.user)  # harian, mulai 60 hari lalu
        self.client.force_authenticate(user=self.user)

    def url(self, habit):
        return reverse("habits_api:habit-detail", args=[habit.pk])

    def check_in(self, habit, *days_back):
        for n in days_back:
            HabitCheckIn.objects.create(habit=habit, checkin_date=days_ago(n))

    # --- GET ---

    def test_get_detail_with_month_stats(self):
        self.check_in(self.habit, 2, 1, 0)

        response = self.client.get(self.url(self.habit))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.json(), {
            "id": self.habit.pk,
            "name": "Bawa tumbler",
            "icon": "leaf",
            "tint": "moss-100",
            "time_of_day": "kapan_saja",
            "frequency_type": "daily",
            "weekdays": None,
            "start_date": "2026-08-27",
            "is_scheduled_today": True,
            "is_done_today": True,
            "current_streak": 3,
            "longest_streak": 3,
            "next_milestone": 7,
            # 1-26 Oktober terjadwal semua, 3 di antaranya check-in: 3/26 = 12%.
            "month_stats": {"month": "2026-10", "done": 3, "scheduled": 26, "rate": 12, "longest": 3},
        })

    def test_rate_is_null_without_scheduled_days(self):
        # Mulai hari ini (Senin), tapi hanya dijadwalkan hari Selasa.
        habit = make_habit(self.user, frequency_type=Habit.Frequency.WEEKDAYS, weekdays=[1], start_date=TODAY)

        data = self.client.get(self.url(habit)).json()

        self.assertEqual(data["month_stats"], {"month": "2026-10", "done": 0, "scheduled": 0, "rate": None, "longest": 0})

    # --- PATCH ---

    def test_patch_changes_only_sent_fields(self):
        response = self.client.patch(self.url(self.habit), {"name": "Bawa tumbler ke kampus"}, format="json")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.json()["name"], "Bawa tumbler ke kampus")
        self.assertIn("month_stats", response.json())
        self.habit.refresh_from_db()
        self.assertEqual(self.habit.name, "Bawa tumbler ke kampus")
        self.assertEqual(self.habit.icon, "leaf")
        self.assertEqual(self.habit.frequency_type, "daily")

    def test_patch_icon_updates_tint(self):
        response = self.client.patch(self.url(self.habit), {"icon": "droplet"}, format="json")

        self.assertEqual(response.json()["tint"], "pink-100")

    def test_patch_weekdays_updates_schedule_and_stats(self):
        response = self.client.patch(self.url(self.habit), {"weekdays": [1]}, format="json")

        data = response.json()
        self.assertEqual(data["frequency_type"], "weekdays")
        self.assertEqual(data["weekdays"], [1])
        self.assertFalse(data["is_scheduled_today"])
        # Selasa di 1-26 Oktober 2026: tanggal 6, 13, 20.
        self.assertEqual(data["month_stats"]["scheduled"], 3)

    def test_patch_all_days_becomes_daily(self):
        habit = make_habit(self.user, frequency_type=Habit.Frequency.WEEKDAYS, weekdays=[1])

        data = self.client.patch(self.url(habit), {"weekdays": [0, 1, 2, 3, 4, 5, 6]}, format="json").json()

        self.assertEqual(data["frequency_type"], "daily")
        self.assertIsNone(data["weekdays"])

    def test_empty_patch_changes_nothing(self):
        response = self.client.patch(self.url(self.habit), {}, format="json")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.json()["name"], "Bawa tumbler")

    def test_invalid_patch_is_rejected(self):
        response = self.client.patch(self.url(self.habit), {"name": "<b></b>", "weekdays": []}, format="json")

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.json(), {
            "name": ["Nama habit tidak boleh hanya berisi tag HTML."],
            "weekdays": ["Pilih minimal satu hari."],
        })
        self.habit.refresh_from_db()
        self.assertEqual(self.habit.name, "Bawa tumbler")

    def test_put_is_not_allowed(self):
        response = self.client.put(self.url(self.habit), {"name": "Baru"}, format="json")
        self.assertEqual(response.status_code, status.HTTP_405_METHOD_NOT_ALLOWED)

    # --- DELETE ---

    def test_delete_habit(self):
        self.check_in(self.habit, 2, 1)
        self.client.post(reverse("habits_api:habit-check-in", args=[self.habit.pk]))  # milestone 3 hari
        event = SustainabilityEvent.objects.get(habit=self.habit)

        response = self.client.delete(self.url(self.habit))

        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertEqual(response.content, b"")
        self.assertFalse(Habit.objects.filter(pk=self.habit.pk).exists())
        self.assertFalse(HabitCheckIn.objects.exists())
        # Pencapaian di Dashboard tetap ada, hanya tautannya ke habit yang kosong.
        event.refresh_from_db()
        self.assertIsNone(event.habit)

    # --- Akses ---

    def test_requires_login(self):
        self.client.force_authenticate(user=None)

        self.assertEqual(self.client.get(self.url(self.habit)).status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertEqual(
            self.client.patch(self.url(self.habit), {"name": "X"}, format="json").status_code,
            status.HTTP_401_UNAUTHORIZED,
        )
        self.assertEqual(self.client.delete(self.url(self.habit)).status_code, status.HTTP_401_UNAUTHORIZED)
        self.habit.refresh_from_db()
        self.assertEqual(self.habit.name, "Bawa tumbler")

    def test_other_users_habit_is_not_found(self):
        other = make_habit(make_user("orang_lain"))

        self.assertEqual(self.client.get(self.url(other)).status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(
            self.client.patch(self.url(other), {"name": "Diambil alih"}, format="json").status_code,
            status.HTTP_404_NOT_FOUND,
        )
        self.assertEqual(self.client.delete(self.url(other)).status_code, status.HTTP_404_NOT_FOUND)
        other.refresh_from_db()
        self.assertEqual(other.name, "Bawa tumbler")

    def test_missing_habit_is_not_found(self):
        response = self.client.get(reverse("habits_api:habit-detail", args=[99999]))
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)


class GoalListApiTests(FrozenClockMixin, APITestCase):
    url = reverse("habits_api:goal-list")

    def setUp(self):
        super().setUp()
        self.user = make_user("tania")
        self.client.force_authenticate(user=self.user)

    def test_requires_login(self):
        self.client.force_authenticate(user=None)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_empty_list(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.json(), [])

    def test_lists_goal_with_progress_and_checklist(self):
        goal = make_goal(self.user)  # target 20 kali, deadline 4 hari lagi
        GoalProgressLog.objects.create(goal=goal, amount=Decimal("7"))
        GoalProgressLog.objects.create(goal=goal, amount=Decimal("5"))
        done = GoalChecklistItem.objects.create(goal=goal, label="Cek jadwal KRL", is_done=True, done_at=FIXED_NOW)
        todo = GoalChecklistItem.objects.create(goal=goal, label="Isi saldo", position=1)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.json(), [{
            "id": goal.pk,
            "title": "Naik transportasi umum 20 kali",
            "category": "transportasi",
            "target_value": 20.0,
            "unit": "kali",
            "start_date": days_ago(25).isoformat(),
            "deadline": (TODAY + timedelta(days=4)).isoformat(),
            "status": "active",
            "progress": 12.0,
            "percent": 60,
            "days_left": 4,
            "is_near_deadline": True,
            "completed_at": None,
            "checklist": [
                {"id": done.pk, "label": "Cek jadwal KRL", "is_done": True, "done_at": "2026-10-26T12:00:00+07:00"},
                {"id": todo.pk, "label": "Isi saldo", "is_done": False, "done_at": None},
            ],
        }])

    def test_numbers_are_sent_as_numbers(self):
        goal = make_goal(self.user, unit=Goal.Unit.KG_CO2E, target_value=Decimal("10.5"))
        GoalProgressLog.objects.create(goal=goal, amount=Decimal("2.25"))

        row = self.client.get(self.url).json()[0]

        self.assertEqual(row["target_value"], 10.5)
        self.assertEqual(row["progress"], 2.25)
        self.assertIsInstance(row["target_value"], float)

    def test_overdue_goal_is_expired_and_saved(self):
        goal = make_goal(self.user, start_date=days_ago(10), deadline=days_ago(1))

        row = self.client.get(self.url).json()[0]

        self.assertEqual(row["status"], "expired")
        self.assertEqual(row["days_left"], -1)
        goal.refresh_from_db()
        self.assertEqual(goal.status, Goal.Status.EXPIRED)

    def test_completed_goal_keeps_its_status(self):
        make_goal(self.user, status=Goal.Status.COMPLETED, completed_at=FIXED_NOW)

        row = self.client.get(self.url).json()[0]

        self.assertEqual(row["status"], "completed")
        self.assertEqual(row["completed_at"], "2026-10-26T12:00:00+07:00")

    def test_other_users_goals_are_hidden(self):
        make_goal(make_user("orang_lain"), title="Rahasia")
        mine = make_goal(self.user)

        data = self.client.get(self.url).json()

        self.assertEqual([g["id"] for g in data], [mine.pk])

    def test_filter_by_category(self):
        make_goal(self.user, category=Goal.Category.TRANSPORTASI)
        plastik = make_goal(self.user, category=Goal.Category.PLASTIK, unit=Goal.Unit.HARI)

        data = self.client.get(self.url, {"category": "plastik"}).json()

        self.assertEqual([g["id"] for g in data], [plastik.pk])

    def test_empty_category_means_no_filter(self):
        make_goal(self.user, category=Goal.Category.TRANSPORTASI)
        make_goal(self.user, category=Goal.Category.PLASTIK)

        response = self.client.get(self.url, {"category": ""})

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.json()), 2)

    def test_invalid_category_is_rejected(self):
        response = self.client.get(self.url, {"category": "ngawur"})
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.json(), {"category": ["Pilihan kategori tidak valid."]})


class GoalCreateApiTests(FrozenClockMixin, APITestCase):
    url = reverse("habits_api:goal-list")

    def setUp(self):
        super().setUp()
        self.user = make_user("tania")
        self.client.force_authenticate(user=self.user)

    def post(self, **fields):
        data = {
            "title": "Naik transportasi umum 20 kali",
            "category": "transportasi",
            "target_value": 20,
            "unit": "kali",
            "deadline": (TODAY + timedelta(days=29)).isoformat(),
        }
        data.update(fields)
        return self.client.post(self.url, data, format="json")

    def test_create_goal_with_checklist(self):
        response = self.post(start_date="2026-10-20", checklist=["Isi saldo kartu", "Cek jadwal KRL"])

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        goal = Goal.objects.get(user=self.user)
        first, second = goal.checklist_items.all()
        self.assertEqual(response.json(), {
            "id": goal.pk,
            "title": "Naik transportasi umum 20 kali",
            "category": "transportasi",
            "target_value": 20.0,
            "unit": "kali",
            "start_date": "2026-10-20",
            "deadline": "2026-11-24",
            "status": "active",
            "progress": 0.0,
            "percent": 0,
            "days_left": 29,
            "is_near_deadline": False,
            "completed_at": None,
            "checklist": [
                {"id": first.pk, "label": "Isi saldo kartu", "is_done": False, "done_at": None},
                {"id": second.pk, "label": "Cek jadwal KRL", "is_done": False, "done_at": None},
            ],
        })
        self.assertEqual([first.position, second.position], [0, 1])

    def test_start_date_defaults_to_today(self):
        response = self.post()

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.json()["start_date"], "2026-10-26")
        self.assertEqual(response.json()["checklist"], [])

    def test_checklist_labels_are_trimmed_and_blanks_dropped(self):
        self.post(checklist=["  Isi saldo kartu  ", "", "   "])

        self.assertEqual(list(GoalChecklistItem.objects.values_list("label", flat=True)), ["Isi saldo kartu"])

    def test_decimal_target_for_kg(self):
        response = self.post(target_value="10.5", unit="kg_co2e")

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.json()["target_value"], 10.5)
        self.assertEqual(Goal.objects.get().target_value, Decimal("10.50"))

    def test_html_is_removed_from_title(self):
        self.post(title="<b>Naik KRL</b>")
        self.assertEqual(Goal.objects.get().title, "Naik KRL")

    def test_title_with_only_html_is_rejected(self):
        response = self.post(title="<b></b>")

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.json(), {"title": ["Nama goal tidak boleh hanya berisi tag HTML."]})

    def test_missing_fields_are_rejected(self):
        response = self.client.post(self.url, {}, format="json")

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.json(), {
            "title": ["Nama goal wajib diisi."],
            "category": ["Pilih kategori goal."],
            "target_value": ["Target wajib diisi."],
            "unit": ["Pilih satuan."],
            "deadline": ["Deadline wajib diisi."],
        })
        self.assertFalse(Goal.objects.exists())

    def test_invalid_values_are_rejected(self):
        response = self.post(category="ngawur", unit="liter", target_value=0, deadline="besok")

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.json(), {
            "category": ["Pilihan kategori tidak valid."],
            "unit": ["Pilihan satuan tidak valid."],
            "target_value": ["Target harus lebih dari 0."],
            "deadline": ["Tanggal tidak valid."],
        })

    def test_fraction_for_whole_unit_is_rejected(self):
        response = self.post(target_value="2.5", unit="kali")

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.json(), {"target_value": ["Untuk satuan kali atau hari, isi dengan bilangan bulat."]})

    def test_too_many_decimal_places_are_rejected(self):
        response = self.post(target_value="1.234", unit="kg_co2e")

        self.assertEqual(response.json(), {"target_value": ["Target maksimal 2 angka di belakang koma."]})

    def test_deadline_before_start_is_rejected(self):
        response = self.post(start_date="2026-11-10", deadline="2026-11-01")

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.json(), {"deadline": ["Deadline tidak boleh sebelum tanggal mulai."]})

    def test_deadline_in_the_past_is_rejected(self):
        response = self.post(start_date="2026-10-01", deadline="2026-10-25")

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.json(), {"deadline": ["Deadline tidak boleh di masa lalu."]})

    def test_deadline_today_is_allowed(self):
        response = self.post(deadline="2026-10-26")
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)

    def test_too_many_checklist_items_are_rejected(self):
        response = self.post(checklist=[f"Item {n}" for n in range(21)])

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.json(), {"checklist": ["Checklist maksimal 20 item."]})
        self.assertFalse(Goal.objects.exists())

    def test_too_long_checklist_label_is_rejected(self):
        response = self.post(checklist=["a" * 121])

        self.assertEqual(response.json(), {"checklist": ["Setiap item checklist maksimal 120 karakter."]})

    def test_checklist_must_be_text(self):
        response = self.post(checklist=[{"label": "Isi saldo"}])

        self.assertEqual(response.json(), {"checklist": ["Setiap item checklist harus berupa teks."]})

    def test_computed_fields_cannot_be_sent(self):
        response = self.post(status="completed", completed_at="2026-10-01T00:00:00+07:00")

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        goal = Goal.objects.get()
        self.assertEqual(goal.status, Goal.Status.ACTIVE)
        self.assertIsNone(goal.completed_at)

    def test_requires_login(self):
        self.client.force_authenticate(user=None)

        response = self.post()

        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertFalse(Goal.objects.exists())


class GoalDetailApiTests(FrozenClockMixin, APITestCase):
    def setUp(self):
        super().setUp()
        self.user = make_user("tania")
        self.goal = make_goal(self.user)  # target 20 kali, deadline 4 hari lagi
        self.client.force_authenticate(user=self.user)

    def url(self, goal):
        return reverse("habits_api:goal-detail", args=[goal.pk])

    def test_get_detail_with_progress_logs(self):
        older = GoalProgressLog.objects.create(
            goal=self.goal, amount=Decimal("7"), note="Ke kampus PP", logged_at=FIXED_NOW - timedelta(days=2)
        )
        newer = GoalProgressLog.objects.create(
            goal=self.goal, amount=Decimal("5"), logged_at=FIXED_NOW - timedelta(hours=1)
        )
        item = GoalChecklistItem.objects.create(goal=self.goal, label="Isi saldo", is_done=True, done_at=FIXED_NOW)

        response = self.client.get(self.url(self.goal))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.json(), {
            "id": self.goal.pk,
            "title": "Naik transportasi umum 20 kali",
            "category": "transportasi",
            "target_value": 20.0,
            "unit": "kali",
            "start_date": days_ago(25).isoformat(),
            "deadline": (TODAY + timedelta(days=4)).isoformat(),
            "status": "active",
            "progress": 12.0,
            "percent": 60,
            "days_left": 4,
            "is_near_deadline": True,
            "completed_at": None,
            "checklist": [
                {"id": item.pk, "label": "Isi saldo", "is_done": True, "done_at": "2026-10-26T12:00:00+07:00"},
            ],
            # Terbaru dulu; amount berupa angka; note boleh kosong.
            "progress_logs": [
                {"id": newer.pk, "amount": 5.0, "note": "", "logged_at": "2026-10-26T11:00:00+07:00"},
                {"id": older.pk, "amount": 7.0, "note": "Ke kampus PP", "logged_at": "2026-10-24T12:00:00+07:00"},
            ],
        })

    def test_goal_without_logs(self):
        data = self.client.get(self.url(self.goal)).json()

        self.assertEqual(data["progress_logs"], [])
        self.assertEqual(data["checklist"], [])

    def test_overdue_goal_is_expired_and_saved(self):
        overdue = make_goal(self.user, deadline=days_ago(1))

        data = self.client.get(self.url(overdue)).json()

        self.assertEqual(data["status"], "expired")
        overdue.refresh_from_db()
        self.assertEqual(overdue.status, Goal.Status.EXPIRED)

    def test_requires_login(self):
        self.client.force_authenticate(user=None)
        response = self.client.get(self.url(self.goal))
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_other_users_goal_is_not_found(self):
        # Goal orang lain yang lewat deadline juga tidak ikut diubah statusnya.
        other = make_goal(make_user("orang_lain"), deadline=days_ago(1))

        response = self.client.get(self.url(other))

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        other.refresh_from_db()
        self.assertEqual(other.status, Goal.Status.ACTIVE)

    def test_missing_goal_is_not_found(self):
        response = self.client.get(reverse("habits_api:goal-detail", args=[99999]))
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_edit_and_delete_are_web_only(self):
        # Mengubah dan menghapus goal hanya di situs web.
        patch = self.client.patch(self.url(self.goal), {"title": "Baru"}, format="json")
        delete = self.client.delete(self.url(self.goal))

        self.assertEqual(patch.status_code, status.HTTP_405_METHOD_NOT_ALLOWED)
        self.assertEqual(delete.status_code, status.HTTP_405_METHOD_NOT_ALLOWED)
        self.assertTrue(Goal.objects.filter(pk=self.goal.pk, title="Naik transportasi umum 20 kali").exists())


class GoalProgressApiTests(FrozenClockMixin, APITestCase):
    def setUp(self):
        super().setUp()
        self.user = make_user("tania")
        self.goal = make_goal(self.user)  # target 20 kali, deadline 4 hari lagi
        self.client.force_authenticate(user=self.user)

    def url(self, goal):
        return reverse("habits_api:goal-progress", args=[goal.pk])

    def post(self, goal=None, **data):
        return self.client.post(self.url(goal or self.goal), data, format="json")

    def test_log_progress(self):
        response = self.post(amount=2, note="Ke kampus PP")

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        data = response.json()
        self.assertFalse(data["goal_completed"])
        self.assertEqual(data["goal"]["id"], self.goal.pk)
        self.assertEqual(data["goal"]["progress"], 2.0)
        self.assertEqual(data["goal"]["percent"], 10)
        log = GoalProgressLog.objects.get(goal=self.goal)
        # Log baru langsung ada di detail goal yang dibalas. logged_at diambil
        # dari log tersimpan: default=timezone.now di model tidak ikut dibekukan
        # oleh FrozenClockMixin, jadi isinya jam sungguhan.
        self.assertEqual(data["goal"]["progress_logs"], [
            {"id": log.pk, "amount": 2.0, "note": "Ke kampus PP",
             "logged_at": timezone.localtime(log.logged_at).isoformat()},
        ])

    def test_note_is_optional(self):
        response = self.post(amount=1)

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(GoalProgressLog.objects.get().note, "")

    def test_reaching_target_completes_goal(self):
        GoalProgressLog.objects.create(goal=self.goal, amount=Decimal("18"))

        response = self.post(amount=2)

        data = response.json()
        self.assertTrue(data["goal_completed"])
        self.assertEqual(data["goal"]["status"], "completed")
        self.assertEqual(data["goal"]["completed_at"], "2026-10-26T12:00:00+07:00")
        # Event untuk Dashboard tercatat, karena lewat services.log_goal_progress.
        self.assertTrue(SustainabilityEvent.objects.filter(
            goal=self.goal, event_type=SustainabilityEvent.EventType.GOAL_COMPLETED
        ).exists())

    def test_completed_goal_is_rejected(self):
        done = make_goal(self.user, status=Goal.Status.COMPLETED, completed_at=FIXED_NOW)

        response = self.post(done, amount=1)

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.json(), {"detail": "Progres hanya bisa dicatat untuk goal yang masih aktif."})
        self.assertFalse(done.progress_logs.exists())

    def test_overdue_goal_is_expired_and_rejected(self):
        overdue = make_goal(self.user, deadline=days_ago(1))

        response = self.post(overdue, amount=1)

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.json(), {"detail": "Progres hanya bisa dicatat untuk goal yang masih aktif."})
        overdue.refresh_from_db()
        self.assertEqual(overdue.status, Goal.Status.EXPIRED)
        self.assertFalse(overdue.progress_logs.exists())

    def test_decimal_amount_for_kg(self):
        kg_goal = make_goal(self.user, unit=Goal.Unit.KG_CO2E, target_value=10)

        response = self.post(kg_goal, amount="0.75")

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.json()["goal"]["progress"], 0.75)

    def test_fraction_for_whole_unit_is_rejected(self):
        response = self.post(amount=1.5)

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.json(), {"amount": ["Untuk satuan kali atau hari, isi dengan bilangan bulat."]})
        self.assertFalse(GoalProgressLog.objects.exists())

    def test_missing_amount_is_rejected(self):
        response = self.client.post(self.url(self.goal), {}, format="json")

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.json(), {"amount": ["Isi jumlah progres."]})

    def test_invalid_amounts_are_rejected(self):
        kg_goal = make_goal(self.user, unit=Goal.Unit.KG_CO2E, target_value=10)
        cases = {
            0: "Jumlah progres harus lebih dari 0.",
            "abc": "Jumlah progres harus berupa angka.",
            "1.234": "Maksimal 2 angka di belakang koma.",
        }
        for amount, message in cases.items():
            with self.subTest(amount=amount):
                response = self.post(kg_goal, amount=amount)
                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
                self.assertEqual(response.json(), {"amount": [message]})

    def test_note_too_long_is_rejected(self):
        response = self.post(amount=1, note="a" * 201)

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.json(), {"note": ["Catatan maksimal 200 karakter."]})

    def test_requires_login(self):
        self.client.force_authenticate(user=None)

        response = self.post(amount=1)

        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertFalse(GoalProgressLog.objects.exists())

    def test_other_users_goal_is_not_found(self):
        other = make_goal(make_user("orang_lain"))

        response = self.post(other, amount=1)

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        self.assertFalse(other.progress_logs.exists())

    def test_missing_goal_is_not_found(self):
        response = self.client.post(reverse("habits_api:goal-progress", args=[99999]), {"amount": 1}, format="json")
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_get_is_not_allowed(self):
        response = self.client.get(self.url(self.goal))
        self.assertEqual(response.status_code, status.HTTP_405_METHOD_NOT_ALLOWED)


class GoalChecklistToggleApiTests(FrozenClockMixin, APITestCase):
    def setUp(self):
        super().setUp()
        self.user = make_user("tania")
        self.goal = make_goal(self.user)
        self.item = GoalChecklistItem.objects.create(goal=self.goal, label="Isi saldo kartu")
        self.client.force_authenticate(user=self.user)

    def url(self, goal, item):
        return reverse("habits_api:goal-checklist-toggle", args=[goal.pk, item.pk])

    def test_toggle_marks_item_done(self):
        response = self.client.post(self.url(self.goal, self.item))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.json(), {
            "id": self.item.pk,
            "label": "Isi saldo kartu",
            "is_done": True,
            "done_at": "2026-10-26T12:00:00+07:00",
        })
        self.item.refresh_from_db()
        self.assertTrue(self.item.is_done)

    def test_toggle_again_marks_item_not_done(self):
        self.client.post(self.url(self.goal, self.item))

        response = self.client.post(self.url(self.goal, self.item))

        self.assertEqual(response.json(), {
            "id": self.item.pk, "label": "Isi saldo kartu", "is_done": False, "done_at": None,
        })
        self.item.refresh_from_db()
        self.assertFalse(self.item.is_done)
        self.assertIsNone(self.item.done_at)

    def test_checklist_does_not_complete_goal(self):
        # Semua item tercentang, tapi goal tetap aktif: selesai hanya lewat progres.
        self.client.post(self.url(self.goal, self.item))

        self.goal.refresh_from_db()
        self.assertEqual(self.goal.status, Goal.Status.ACTIVE)
        self.assertFalse(SustainabilityEvent.objects.exists())

    def test_finished_goal_can_still_be_toggled(self):
        expired = make_goal(self.user, status=Goal.Status.EXPIRED, deadline=days_ago(1))
        item = GoalChecklistItem.objects.create(goal=expired, label="Cek jadwal KRL")

        response = self.client.post(self.url(expired, item))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.json()["is_done"])

    def test_requires_login(self):
        self.client.force_authenticate(user=None)

        response = self.client.post(self.url(self.goal, self.item))

        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)
        self.item.refresh_from_db()
        self.assertFalse(self.item.is_done)

    def test_other_users_item_is_not_found(self):
        other_goal = make_goal(make_user("orang_lain"))
        other_item = GoalChecklistItem.objects.create(goal=other_goal, label="Punya orang lain")

        response = self.client.post(self.url(other_goal, other_item))

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        other_item.refresh_from_db()
        self.assertFalse(other_item.is_done)

    def test_item_from_another_goal_is_not_found(self):
        # Goal kedua milik pengguna sendiri, tapi item-nya bukan bagian goal di URL.
        second_goal = make_goal(self.user, title="Kurangi plastik")

        response = self.client.post(self.url(second_goal, self.item))

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        self.item.refresh_from_db()
        self.assertFalse(self.item.is_done)

    def test_missing_item_is_not_found(self):
        response = self.client.post(
            reverse("habits_api:goal-checklist-toggle", args=[self.goal.pk, 99999])
        )
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_get_is_not_allowed(self):
        response = self.client.get(self.url(self.goal, self.item))
        self.assertEqual(response.status_code, status.HTTP_405_METHOD_NOT_ALLOWED)


class HabitCheckInApiTests(FrozenClockMixin, APITestCase):
    def setUp(self):
        super().setUp()
        self.user = make_user("tania")
        self.habit = make_habit(self.user)
        self.client.force_authenticate(user=self.user)

    def url(self, habit):
        return reverse("habits_api:habit-check-in", args=[habit.pk])

    def check_in_before(self, *days_back):
        for n in days_back:
            HabitCheckIn.objects.create(habit=self.habit, checkin_date=days_ago(n))

    def test_check_in_today(self):
        response = self.client.post(self.url(self.habit))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        data = response.json()
        self.assertEqual(data["milestones"], [])
        self.assertEqual(data["habit"]["id"], self.habit.pk)
        self.assertTrue(data["habit"]["is_done_today"])
        self.assertEqual(data["habit"]["current_streak"], 1)
        self.assertTrue(HabitCheckIn.objects.filter(habit=self.habit, checkin_date=TODAY).exists())

    def test_reaching_a_milestone_is_reported(self):
        self.check_in_before(2, 1)

        data = self.client.post(self.url(self.habit)).json()

        self.assertEqual(data["milestones"], [{"days": 3}])
        self.assertEqual(data["habit"]["current_streak"], 3)
        self.assertEqual(data["habit"]["next_milestone"], 7)
        # Event untuk Dashboard tetap tercatat, karena check-in lewat services.check_in.
        self.assertTrue(SustainabilityEvent.objects.filter(habit=self.habit, milestone_days=3).exists())

    def test_several_milestones_are_sorted(self):
        self.check_in_before(6, 5, 4, 3, 2, 1)

        data = self.client.post(self.url(self.habit)).json()

        self.assertEqual(data["milestones"], [{"days": 3}, {"days": 7}])

    def test_second_check_in_is_harmless(self):
        self.check_in_before(2, 1)
        self.client.post(self.url(self.habit))

        response = self.client.post(self.url(self.habit))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.json()["milestones"], [])  # milestone tidak dikirim dua kali
        self.assertEqual(HabitCheckIn.objects.filter(habit=self.habit, checkin_date=TODAY).count(), 1)

    def test_habit_not_scheduled_today_is_rejected(self):
        # TODAY hari Senin (0); habit ini hanya hari Selasa (1).
        tuesday_only = make_habit(self.user, frequency_type=Habit.Frequency.WEEKDAYS, weekdays=[1])

        response = self.client.post(self.url(tuesday_only))

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        # detail berupa string, supaya aplikasi bisa langsung menampilkannya.
        self.assertEqual(response.json(), {"detail": "Habit ini tidak dijadwalkan pada hari tersebut."})
        self.assertFalse(tuesday_only.checkins.exists())

    def test_requires_login(self):
        self.client.force_authenticate(user=None)
        response = self.client.post(self.url(self.habit))
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertFalse(self.habit.checkins.exists())

    def test_other_users_habit_is_not_found(self):
        other = make_habit(make_user("orang_lain"))

        response = self.client.post(self.url(other))

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        self.assertFalse(other.checkins.exists())

    def test_missing_habit_is_not_found(self):
        response = self.client.post(reverse("habits_api:habit-check-in", args=[99999]))
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_get_is_not_allowed(self):
        response = self.client.get(self.url(self.habit))
        self.assertEqual(response.status_code, status.HTTP_405_METHOD_NOT_ALLOWED)


class HabitUndoApiTests(FrozenClockMixin, APITestCase):
    def setUp(self):
        super().setUp()
        self.user = make_user("tania")
        self.habit = make_habit(self.user)
        self.client.force_authenticate(user=self.user)

    def url(self, habit):
        return reverse("habits_api:habit-undo", args=[habit.pk])

    def check_in(self, *days_back):
        for n in days_back:
            HabitCheckIn.objects.create(habit=self.habit, checkin_date=days_ago(n))

    def test_undo_today(self):
        self.check_in(2, 1, 0)

        response = self.client.post(self.url(self.habit))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        data = response.json()
        self.assertEqual(list(data), ["habit"])  # undo tidak mengirim milestones
        self.assertEqual(data["habit"]["id"], self.habit.pk)
        self.assertFalse(data["habit"]["is_done_today"])
        # Hari ini belum check-in tidak memutus streak: tetap 2 dari kemarin.
        self.assertEqual(data["habit"]["current_streak"], 2)
        self.assertFalse(HabitCheckIn.objects.filter(habit=self.habit, checkin_date=TODAY).exists())

    def test_only_todays_check_in_is_removed(self):
        self.check_in(2, 1, 0)

        self.client.post(self.url(self.habit))

        self.assertEqual(
            sorted(self.habit.checkins.values_list("checkin_date", flat=True)),
            [days_ago(2), days_ago(1)],
        )

    def test_undo_without_check_in_is_harmless(self):
        response = self.client.post(self.url(self.habit))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertFalse(response.json()["habit"]["is_done_today"])

    def test_milestone_event_is_kept(self):
        # Event yang sudah dikirim ke Dashboard tidak ditarik kembali.
        self.check_in(2, 1)
        self.client.post(reverse("habits_api:habit-check-in", args=[self.habit.pk]))

        self.client.post(self.url(self.habit))

        self.assertTrue(SustainabilityEvent.objects.filter(habit=self.habit, milestone_days=3).exists())

    def test_requires_login(self):
        self.check_in(0)
        self.client.force_authenticate(user=None)

        response = self.client.post(self.url(self.habit))

        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertTrue(self.habit.checkins.filter(checkin_date=TODAY).exists())

    def test_other_users_habit_is_not_found(self):
        other = make_habit(make_user("orang_lain"))
        HabitCheckIn.objects.create(habit=other, checkin_date=TODAY)

        response = self.client.post(self.url(other))

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        self.assertTrue(other.checkins.filter(checkin_date=TODAY).exists())

    def test_missing_habit_is_not_found(self):
        response = self.client.post(reverse("habits_api:habit-undo", args=[99999]))
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_get_is_not_allowed(self):
        response = self.client.get(self.url(self.habit))
        self.assertEqual(response.status_code, status.HTTP_405_METHOD_NOT_ALLOWED)
