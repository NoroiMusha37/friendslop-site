import json

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.utils import timezone

from accounts.models import User
from exercises.models import Exercise, PlanExercise, PlanMode, TrainingPlan
from exercises.tests.helpers import make_exercise


def exercise_item(name, **fields):
    return {
        "name": name,
        "description": "Do it.",
        "muscle_categories": ["CHEST"],
        "load_category": "BODYWEIGHT",
        "intensity": 2,
        **fields,
    }


@pytest.fixture
def seed_file(tmp_path):
    def write(exercises, plans=()):
        path = tmp_path / "seed.json"
        path.write_text(json.dumps({"exercises": exercises, "plans": list(plans)}), encoding="utf-8")
        return path

    return write


@pytest.fixture
def owner(db):
    return User.objects.create_user("oleksandr", "oleksandr@example.com", "Strong-pass-2026")


def seed(path, **options):
    call_command("seed_exercises", file=path, **options)


def test_creates_exercises_and_plans_in_order(seed_file, owner):
    path = seed_file(
        [exercise_item("Push-up"), exercise_item("Squat", muscle_categories=["LEGS"])],
        [{"name": "Day one", "exercises": ["Squat", "push-up", "Squat"]}],
    )

    seed(path)

    assert Exercise.objects.count() == 2
    plan = TrainingPlan.objects.get()
    assert (plan.user, plan.mode, plan.source_plan) == (owner, PlanMode.MANUAL, None)
    assert [(item.order, item.exercise.name) for item in plan.items.all()] == [
        (0, "Squat"),
        (1, "Push-up"),
        (2, "Squat"),
    ]


def test_rerun_skips_existing_and_keeps_edits(seed_file, owner):
    path = seed_file(
        [exercise_item("Push-up")],
        [{"name": "Day one", "exercises": ["Push-up"]}],
    )
    seed(path)
    Exercise.objects.update(description="Edited in the admin.")

    seed(path)

    assert Exercise.objects.get().description == "Edited in the admin."
    assert TrainingPlan.objects.count() == 1
    assert PlanExercise.objects.count() == 1


def test_existing_name_is_matched_ignoring_case_and_archived(seed_file, owner):
    make_exercise("PUSH-UP", archived_at=timezone.now())

    seed(seed_file([exercise_item("push-up")]))

    assert Exercise.objects.count() == 1


def test_plan_can_use_exercise_missing_from_the_file(seed_file, owner):
    make_exercise("Plank")

    seed(seed_file([], [{"name": "Core", "exercises": ["Plank"]}]))

    assert TrainingPlan.objects.get().items.get().exercise.name == "Plank"


def test_missing_owner_saves_nothing(seed_file, db):
    with pytest.raises(CommandError, match="oleksandr"):
        seed(seed_file([exercise_item("Push-up")]))

    assert not Exercise.objects.exists()


def test_owner_can_be_chosen(seed_file, owner, friend):
    seed(
        seed_file([exercise_item("Push-up")], [{"name": "Day one", "exercises": ["Push-up"]}]),
        owner="friend",
    )

    assert TrainingPlan.objects.get().user == friend


@pytest.mark.parametrize(
    ("existing", "message"),
    [
        (None, "doesn't exist"),
        ("Old curl", "archived"),
    ],
)
def test_bad_plan_exercise_rolls_everything_back(seed_file, owner, existing, message):
    if existing:
        make_exercise(existing, archived_at=timezone.now())
    path = seed_file(
        [exercise_item("Push-up")],
        [{"name": "Broken", "exercises": ["Push-up", "Old curl"]}],
    )

    with pytest.raises(CommandError, match=message):
        seed(path)

    assert Exercise.objects.filter(name="Push-up").count() == 0
    assert not TrainingPlan.objects.exists()


@pytest.mark.parametrize(
    "exercises",
    [
        [exercise_item("Push-up", intensity=6)],
        [exercise_item("Push-up", muscle_categories=[])],
        [exercise_item("Push-up", load_category="EXTREME")],
        [exercise_item("Push-up"), exercise_item("PUSH-UP")],
    ],
)
def test_invalid_file_is_rejected(seed_file, owner, exercises):
    with pytest.raises(CommandError, match="Invalid seed file"):
        seed(seed_file(exercises))

    assert not Exercise.objects.exists()


def test_missing_file_is_rejected(tmp_path, owner):
    with pytest.raises(CommandError, match="File not found"):
        seed(tmp_path / "nope.json")
