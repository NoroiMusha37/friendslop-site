from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from pydantic import ValidationError

from accounts.models import User
from exercises.schemas import SeedData
from exercises.seeding import seed_exercises

DEFAULT_FILE = settings.BASE_DIR / "data" / "exercises.json"


class Command(BaseCommand):
    help = "Create the exercises and training plans of the seed file; existing ones (by name) are skipped"

    def add_arguments(self, parser):
        parser.add_argument("--file", type=Path, default=DEFAULT_FILE)
        parser.add_argument("--owner", default="oleksandr", help="Username that owns the seeded plans")

    def handle(self, *args, file, owner, **options):
        if not file.is_file():
            raise CommandError(f"File not found: {file}")
        try:
            data = SeedData.model_validate_json(file.read_text(encoding="utf-8"))
        except ValidationError as error:
            raise CommandError(f"Invalid seed file {file}:\n{error}") from error
        try:
            user = User.objects.get(username=owner)
        except User.DoesNotExist:
            raise CommandError(f"User '{owner}' doesn't exist; create it first (make admin).") from None
        try:
            result = seed_exercises(data, user)
        except ValueError as error:
            raise CommandError(str(error)) from error
        self.stdout.write(
            self.style.SUCCESS(
                f"Exercises: {result['exercises_created']} created, {result['exercises_skipped']} skipped. "
                f"Plans: {result['plans_created']} created, {result['plans_skipped']} skipped.",
            ),
        )
