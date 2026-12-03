from django.db import transaction

from accounts.models import User
from exercises.models import Exercise, PlanExercise, PlanMode, TrainingPlan
from exercises.schemas import SeedData


@transaction.atomic
def seed_exercises(data: SeedData, owner: User) -> dict[str, int]:
    """Create the exercises and plans of `data` that don't exist yet; existing ones are left untouched.

    Matching is by name ignoring case. A plan may use an exercise already in the database that the file doesn't
    list, but not an archived one: the API refuses such plans too. Raises `ValueError` before saving a bad plan.
    """
    result = {
        "exercises_created": 0,
        "exercises_skipped": 0,
        "plans_created": 0,
        "plans_skipped": 0,
    }
    for item in data.exercises:
        # Archived exercises count too: their names stay reserved by the unique constraint
        if Exercise.objects.filter(name__iexact=item.name).exists():
            result["exercises_skipped"] += 1
            continue
        Exercise.objects.create(**item.model_dump())
        result["exercises_created"] += 1

    for item in data.plans:
        if TrainingPlan.objects.filter(name__iexact=item.name).exists():
            result["plans_skipped"] += 1
            continue
        exercises = []
        for name in item.exercises:
            exercise = Exercise.objects.filter(name__iexact=name).first()
            if exercise is None:
                raise ValueError(f"Plan '{item.name}': exercise '{name}' doesn't exist.")
            if exercise.is_archived:
                raise ValueError(f"Plan '{item.name}': exercise '{name}' is archived.")
            exercises.append(exercise)
        plan = TrainingPlan.objects.create(
            name=item.name,
            user=owner,
            mode=PlanMode.MANUAL,
        )
        PlanExercise.objects.bulk_create(
            PlanExercise(plan=plan, exercise=exercise, order=order) for order, exercise in enumerate(exercises)
        )
        result["plans_created"] += 1
    return result
