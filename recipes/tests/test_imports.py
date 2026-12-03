import hashlib
import hmac
import json
import uuid

import pytest
import requests
import responses
from django.conf import settings
from django.urls import reverse

from recipes.imports import build_instructions, pick_cooking_method
from recipes.models import ImportStatus, Ingredient, Recipe, RecipeImport
from recipes.schemas import OctoRecipe

REEL = "https://www.instagram.com/reel/DcqUwgqugH2/"
JOB_ID = uuid.UUID("1b4e28ba-2fa1-11d2-883f-0016d3cca427")


def octo_url(path):
    return f"{settings.OCTO_BASE_URL.rstrip('/')}/api/recipes/{path}"


@pytest.fixture
def octo():
    """Fake Octo: register replies with `octo.post(octo_url("parse"), ...)`; real requests are blocked."""
    with responses.RequestsMock(assert_all_requests_are_fired=False) as mock:
        yield mock


@pytest.fixture
def pending_import(admin):
    return RecipeImport.objects.create(
        author=admin,
        url=REEL,
        octo_job_id=JOB_ID,
    )


def parsed_recipe(**overrides):
    return {
        "title": "Tomato pasta",
        "servings": 2,
        "ingredients": [
            {"name": "Tomato", "quantity": 3, "unit": None, "notes": None},
            {"name": "spaghetti", "quantity": 200, "unit": "g", "notes": "dry"},
        ],
        "steps": [{"order": 1, "instruction": "Boil the pasta.", "method": "boil"}],
        "cooking_methods": ["boil"],
        "equipment": ["pot"],
        "total_time_min": 20,
        **overrides,
    }


def webhook_body(job_id=JOB_ID, status="success", recipe=None, error=None):
    return json.dumps(
        {
            "job_id": str(job_id),
            "status": status,
            "recipe": recipe if recipe is not None or status != "success" else parsed_recipe(),
            "error": error,
        }
    ).encode()


def send_webhook(api_client, body, secret=None):
    signature = hmac.new(
        (secret or settings.OCTO_WEBHOOK_SECRET).encode(),
        body,
        hashlib.sha256,
    ).hexdigest()
    return api_client.post(
        reverse("recipe-import-webhook"),
        body,
        content_type="application/json",
        HTTP_X_OCTO_SIGNATURE=f"sha256={signature}",
    )


# Starting an import


def test_regular_user_cant_import(user_client):
    response = user_client.post(reverse("recipe-import-list"), {"url": REEL})
    assert response.status_code == 403
    assert user_client.get(reverse("recipe-import-list")).status_code == 403


def test_import_sends_reel_to_octo(admin_client, octo):
    octo.post(octo_url("parse"), json={"job_id": str(JOB_ID), "status": "pending"}, status=202)

    response = admin_client.post(reverse("recipe-import-list"), {"url": REEL + "?igsh=abc"})

    assert response.status_code == 201
    assert response.data["status"] == ImportStatus.PENDING
    assert response.data["url"] == REEL
    sent = octo.calls[0].request
    assert sent.headers["X-API-Key"] == settings.OCTO_API_KEY
    assert json.loads(sent.body) == {"url": REEL, "callback_url": settings.OCTO_CALLBACK_URL}
    assert RecipeImport.objects.get().octo_job_id == JOB_ID


def test_url_refused_by_octo_is_a_field_error(admin_client, octo):
    octo.post(
        octo_url("parse"),
        json={"detail": [{"loc": ["body", "url"], "msg": "Value error, only Instagram reels are supported"}]},
        status=422,
    )

    response = admin_client.post(reverse("recipe-import-list"), {"url": "https://example.com/x"})

    assert response.status_code == 400
    assert response.data == {"url": ["only Instagram reels are supported"]}
    assert not RecipeImport.objects.exists()


@pytest.mark.parametrize(
    "reply",
    [
        {"body": requests.ConnectionError()},
        {"status": 401, "json": {"detail": "Invalid or missing X-API-Key"}},
        {"status": 500},
    ],
)
def test_octo_failure_saves_nothing(admin_client, octo, reply):
    octo.post(octo_url("parse"), **reply)

    response = admin_client.post(reverse("recipe-import-list"), {"url": REEL})

    assert response.status_code == 503
    assert not RecipeImport.objects.exists()


def test_reel_already_imported_gives_409(admin_client, pending_import, recipe):
    pending_import.status = ImportStatus.SUCCESS
    pending_import.recipe = recipe
    pending_import.save()

    response = admin_client.post(reverse("recipe-import-list"), {"url": REEL})

    assert response.status_code == 409
    assert response.data["recipe_id"] == recipe.id


def test_reel_being_imported_gives_409(admin_client, pending_import):
    response = admin_client.post(reverse("recipe-import-list"), {"url": REEL})

    assert response.status_code == 409
    assert response.data["import_id"] == pending_import.id


@pytest.mark.parametrize("status", [ImportStatus.FAILED, ImportStatus.SUCCESS])
def test_failed_or_deleted_import_can_be_repeated(admin_client, octo, pending_import, status):
    # SUCCESS without a recipe: the imported recipe was deleted since
    pending_import.status = status
    pending_import.save()
    octo.post(octo_url("parse"), json={"job_id": str(uuid.uuid4()), "status": "pending"}, status=202)

    response = admin_client.post(reverse("recipe-import-list"), {"url": REEL})

    assert response.status_code == 201


# Webhook


def test_webhook_with_bad_signature_is_refused(api_client, pending_import):
    response = send_webhook(api_client, webhook_body(), secret="wrong")

    assert response.status_code == 401
    pending_import.refresh_from_db()
    assert pending_import.status == ImportStatus.PENDING


def test_webhook_creates_recipe(api_client, pending_import, ingredient):
    response = send_webhook(api_client, webhook_body())

    assert response.status_code == 204
    pending_import.refresh_from_db()
    recipe = pending_import.recipe
    assert pending_import.status == ImportStatus.SUCCESS
    assert pending_import.unmatched_ingredients == ["spaghetti"]
    assert recipe.title == "Tomato pasta"
    assert recipe.cooking_method == "BOILED"
    assert list(recipe.ingredients.all()) == [ingredient]
    assert "- 200 g spaghetti (dry)" in recipe.instructions
    assert list(recipe.links.values_list("url", flat=True)) == [REEL]


def test_repeated_webhook_creates_one_recipe(api_client, pending_import, ingredient):
    send_webhook(api_client, webhook_body())
    response = send_webhook(api_client, webhook_body())

    assert response.status_code == 204
    assert Recipe.objects.count() == 1


def test_failed_job_marks_import_failed(api_client, pending_import):
    send_webhook(api_client, webhook_body(status="failed", error="no_recipe: nothing found"))

    pending_import.refresh_from_db()
    assert pending_import.status == ImportStatus.FAILED
    assert pending_import.error == "no_recipe: nothing found"


def test_recipe_without_known_ingredients_fails(api_client, pending_import):
    send_webhook(api_client, webhook_body())

    pending_import.refresh_from_db()
    assert pending_import.status == ImportStatus.FAILED
    assert pending_import.unmatched_ingredients == ["tomato", "spaghetti"]
    assert not Recipe.objects.exists()


def test_webhook_for_unknown_job_asks_octo_to_retry(api_client, db):
    # Octo can answer before the import is saved; a non-2xx answer makes it send again
    response = send_webhook(api_client, webhook_body(job_id=uuid.uuid4()))

    assert response.status_code == 404


# Refresh


def test_refresh_applies_octo_job_state(admin_client, octo, pending_import):
    Ingredient.objects.create(name="tomato")
    octo.get(octo_url(f"parse/{JOB_ID}"), json={"status": "success", "recipe": parsed_recipe()})

    response = admin_client.post(reverse("recipe-import-refresh", args=[pending_import.id]))

    assert response.status_code == 200
    assert response.data["status"] == ImportStatus.SUCCESS
    assert response.data["recipe"] is not None


def test_refresh_of_job_octo_lost_fails_import(admin_client, octo, pending_import):
    octo.get(octo_url(f"parse/{JOB_ID}"), status=404)

    response = admin_client.post(reverse("recipe-import-refresh", args=[pending_import.id]))

    assert response.data["status"] == ImportStatus.FAILED


# Mapping


@pytest.mark.parametrize(
    ("methods", "expected"),
    [
        (["soak", "blend", "fry", "bake"], "FRIED"),
        (["Sautéed"], "FRIED"),
        (["blend"], "OTHER"),
        ([], "OTHER"),
    ],
)
def test_cooking_method_is_first_known_one(methods, expected):
    assert pick_cooking_method(methods) == expected


def test_instructions_keep_amounts_steps_and_details():
    parsed = OctoRecipe.model_validate(
        parsed_recipe(
            ingredients=[
                {"name": "flour", "quantity": 0.5, "unit": "cup"},
                {"name": "salt", "quantity": "to taste"},
                {"name": "sugar", "quantity": "1/2", "unit": "tsp"},
                {"name": "eggs", "quantity": None},
            ],
            steps=[
                {"order": 2, "instruction": "Bake.", "temperature": {"value": 180, "unit": "C"}, "duration_min": 25},
                {"order": 1, "instruction": "Mix."},
            ],
        )
    )

    assert build_instructions(parsed) == (
        "Servings: 2\nTotal time: 20 min\n\n"
        "Ingredients:\n- 0.5 cup flour\n- salt, to taste\n- 1/2 tsp sugar\n- eggs\n\n"
        "Steps:\n1. Mix.\n2. Bake. (180°C, 25 min)\n\n"
        "Equipment: pot"
    )
