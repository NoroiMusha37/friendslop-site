# exercises

## Purpose

The training domain: exercises, their shared links and reviews, immutable training plans, favourites and the training randomizer (`/api/v1/exercises/`, `/api/v1/plans/`).

## Ownership

- `models.py`: `Exercise`, `ExerciseLink`, `ExerciseExerciseLink`, `ExerciseReview`, `TrainingPlan`, `PlanExercise`, `UserFavouritePlan`, and the `MuscleCategory`, `LoadCategory` and `PlanMode` choices
- `views.py`, `urls.py`, `serializers.py`: exercises (plus links and reviews through the `common` mixins), archive / restore, plans, favourites
- `filters.py`: exercise and plan list filters
- `randomizer.py` + `schemas.py`: picks exercises for `/exercises/random/` and checks its query parameters
- `exceptions.py`: `ExerciseArchived` (409)
- `admin.py`: Django admin pages; nothing can be deleted, plans are view-only
- `seeding.py` + `management/commands/seed_exercises.py`: the seeder; `schemas.py` (`SeedData`) checks the seed file

## Local Contracts

- Exercises are never deleted, only archived. An archived exercise is read-only (fields, links, reviews) and hidden from the randomizer; YouTube refresh still updates its links
- `ExerciseLink` is one row per url, shared through `ExerciseExerciseLink`. Detaching removes only the relation
- Plans are immutable and never deleted: editing saves a new plan with `source_plan`. A plan containing an archived exercise can't be copied until it is restored, but can be favourited
- Favourites are personal to each admin and never inherited by a copy
- Seeder: `python manage.py seed_exercises [--file data/exercises.json] [--owner oleksandr]` creates the file's exercises, then its plans (MANUAL, owned by `--owner`, exercises by name in order). Matching is by name ignoring case: existing exercises (archived too) and plans are skipped and never updated. All or nothing: a missing owner, an unknown or archived exercise in a plan, or an invalid file saves nothing
- `data/exercises.json` is git-ignored like all of `data/` (also excluded from the Docker image, visible through the `.:/app` mount), so tests build their own seed files
- List filters apply only to `list`, so archived exercises and old plan versions stay reachable by id

## Work Guidance

## Verification

- `docker compose run --rm web pytest exercises`

## Child DOX Index

None.
