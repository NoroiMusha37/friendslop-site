"""Importing recipes from Instagram reels through Octo: starting an import and turning Octo's result into a recipe."""

import logging
from urllib.parse import urlsplit, urlunsplit

from django.db import transaction

from common.links import prepare_links, save_links
from recipes import octo
from recipes.models import CookingMethod, ImportStatus, Ingredient, Recipe, RecipeImport, clean_ingredient_name
from recipes.schemas import OctoRecipe, OctoResult

logger = logging.getLogger(__name__)

TITLE_MAX_LENGTH = Recipe._meta.get_field("title").max_length
# Octo writes cooking methods as free English words; the first one containing a known word sets the recipe's method
METHOD_WORDS = {
    "bake": CookingMethod.BAKED,
    "roast": CookingMethod.BAKED,
    "fry": CookingMethod.FRIED,
    "fried": CookingMethod.FRIED,
    "saut": CookingMethod.FRIED,  # sauté, saute, sautéed
    "boil": CookingMethod.BOILED,
    "stew": CookingMethod.STEWED,
    "simmer": CookingMethod.STEWED,
    "braise": CookingMethod.STEWED,
    "grill": CookingMethod.GRILLED,
    "steam": CookingMethod.STEAMED,
    "raw": CookingMethod.RAW,
    "no-cook": CookingMethod.RAW,
}


class ImportConflict(Exception):
    """The reel is already imported or being imported; `data` is the 409 answer, with the id to open instead."""

    def __init__(self, data: dict):
        super().__init__(data["detail"])
        self.data = data


def clean_reel_url(url: str) -> str:
    """Instagram's share button adds a different `?igsh=` to every copy of a link; without it they compare equal."""
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))


def start_import(author, url: str) -> RecipeImport:
    url = clean_reel_url(url)
    if done := RecipeImport.objects.filter(url=url, recipe__isnull=False).first():
        raise ImportConflict({"detail": "This reel is already imported.", "recipe_id": done.recipe_id})
    if waiting := RecipeImport.objects.filter(url=url, status=ImportStatus.PENDING).first():
        raise ImportConflict({"detail": "This reel is already being imported.", "import_id": waiting.id})
    # Saved only after Octo accepts it; a webhook that comes before the save gets 404 and Octo retries it
    return RecipeImport.objects.create(
        author=author,
        url=url,
        octo_job_id=octo.submit(url),
    )


def refresh_import(recipe_import: RecipeImport) -> RecipeImport:
    """Asks Octo for the job's state, for imports whose webhook never came."""
    if recipe_import.status != ImportStatus.PENDING:
        return recipe_import
    result = octo.get_job(recipe_import.octo_job_id)
    if result is None:
        result = OctoResult(status="failed", error="Octo has no record of this job.")
    return apply_result(recipe_import.octo_job_id, result)


def apply_result(job_id, result: OctoResult) -> RecipeImport | None:
    """Stores a finished job's outcome once; a repeated delivery or a still-running job changes nothing. None if no
    import has this job id."""
    with transaction.atomic():
        # Locked, so a webhook and a refresh arriving together create one recipe
        recipe_import = RecipeImport.objects.select_for_update().filter(octo_job_id=job_id).first()
        if recipe_import is None or recipe_import.status != ImportStatus.PENDING:
            return recipe_import
        if result.status == "failed":
            _fail(recipe_import, result.error or "Octo couldn't parse this reel.")
        elif result.status == "success":
            _create_recipe(recipe_import, result.recipe or OctoRecipe())
    return recipe_import


def _fail(recipe_import: RecipeImport, error: str) -> None:
    recipe_import.status = ImportStatus.FAILED
    recipe_import.error = error
    recipe_import.save(update_fields=["status", "error", "unmatched_ingredients"])
    logger.info("Recipe import %s failed: %s", recipe_import.id, error)


def _create_recipe(recipe_import: RecipeImport, parsed: OctoRecipe) -> None:
    ingredients, unmatched = match_ingredients([i.name for i in parsed.ingredients])
    recipe_import.unmatched_ingredients = unmatched
    if not ingredients:
        _fail(recipe_import, "None of the parsed ingredients are known.")
        return
    shortcode = urlsplit(recipe_import.url).path.rstrip("/").rsplit("/", 1)[-1]
    recipe = Recipe.objects.create(
        title=(parsed.title or f"Imported recipe {shortcode}")[:TITLE_MAX_LENGTH],
        instructions=build_instructions(parsed),
        cooking_method=pick_cooking_method(parsed.cooking_methods),
    )
    recipe.ingredients.set(ingredients)
    save_links(recipe, prepare_links([recipe_import.url]))  # not YouTube, so nothing is fetched
    recipe_import.status = ImportStatus.SUCCESS
    recipe_import.recipe = recipe
    recipe_import.save(update_fields=["status", "recipe", "unmatched_ingredients"])
    logger.info("Recipe import %s created recipe %s", recipe_import.id, recipe.id)


def match_ingredients(names: list[str]) -> tuple[list[Ingredient], list[str]]:
    """Known ingredients (exact name after the usual cleanup), each once, and the names that match none."""
    cleaned = list(dict.fromkeys(clean_ingredient_name(name) for name in names))
    by_name = Ingredient.objects.in_bulk(cleaned, field_name="name")
    return [by_name[n] for n in cleaned if n in by_name], [n for n in cleaned if n not in by_name]


def pick_cooking_method(methods: list[str]) -> str:
    for method in methods:
        for word, cooking_method in METHOD_WORDS.items():
            if word in method.lower():
                return cooking_method
    return CookingMethod.OTHER


def _number(value: float) -> str:
    return f"{value:g}"  # 200.0 -> "200", 0.5 -> "0.5"


def build_instructions(parsed: OctoRecipe) -> str:
    """The full recipe as text: our recipes keep amounts, steps and the rest only in `instructions`."""
    sections = []
    facts = []
    if parsed.servings:
        facts.append(f"Servings: {parsed.servings}")
    if parsed.total_time_min:
        facts.append(f"Total time: {_number(parsed.total_time_min)} min")
    if facts:
        sections.append("\n".join(facts))
    if parsed.ingredients:
        lines = []
        for ingredient in parsed.ingredients:
            quantity = ingredient.quantity
            if isinstance(quantity, float):
                quantity = _number(quantity)
            phrase = None
            if quantity and not quantity[0].isdigit():  # "to taste", "a pinch" read better after the name
                quantity, phrase = None, quantity
            line = " ".join(part for part in (quantity, ingredient.unit, ingredient.name) if part)
            if phrase:
                line += f", {phrase}"
            if ingredient.notes:
                line += f" ({ingredient.notes})"
            lines.append(f"- {line}")
        sections.append("Ingredients:\n" + "\n".join(lines))
    if parsed.steps:
        lines = []
        for number, step in enumerate(sorted(parsed.steps, key=lambda s: s.order), start=1):
            extras = []
            if step.temperature:
                extras.append(f"{_number(step.temperature.value)}°{step.temperature.unit}")
            if step.duration_min:
                extras.append(f"{_number(step.duration_min)} min")
            suffix = f" ({', '.join(extras)})" if extras else ""
            lines.append(f"{number}. {step.instruction}{suffix}")
        sections.append("Steps:\n" + "\n".join(lines))
    if parsed.equipment:
        sections.append("Equipment: " + ", ".join(parsed.equipment))
    return "\n\n".join(sections) or "Octo found no details in this reel."
