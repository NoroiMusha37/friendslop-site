from django.conf import settings
from django.db import models

from common.models import BaseLink, BaseReview


def clean_ingredient_name(name: str) -> str:
    """Basic cleanup of a name typed by hand: lowercase, trimmed, single spaces."""
    return " ".join(name.split()).lower()


class Ingredient(models.Model):
    name = models.CharField(max_length=100, unique=True)

    def __str__(self):
        return self.name

    def clean(self):
        # Runs in Django admin forms before the unique check, so "Tomato " is caught as a duplicate of "tomato"
        self.name = clean_ingredient_name(self.name)


class IngredientPair(models.Model):
    """How well two ingredients go together, computed from RecipeNLG (PMI). Only pairs with a score of 0 or more are
    stored; a missing pair means the two never fit. Each pair is stored once, with the smaller id as `ingredient_a`."""

    ingredient_a = models.ForeignKey(
        Ingredient,
        on_delete=models.CASCADE,
        related_name="+",
    )
    ingredient_b = models.ForeignKey(
        Ingredient,
        on_delete=models.CASCADE,
        related_name="+",
    )
    score = models.FloatField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["ingredient_a", "ingredient_b"],
                name="unique_ingredient_pair",
            ),
            models.CheckConstraint(
                condition=models.Q(ingredient_a__lt=models.F("ingredient_b")),
                name="ingredient_pair_ordered",
            ),
            models.CheckConstraint(
                condition=models.Q(score__gte=0),
                name="ingredient_pair_score_not_negative",
            ),
        ]

    def __str__(self):
        return f"{self.ingredient_a} + {self.ingredient_b} ({self.score:.2f})"


class CookingMethod(models.TextChoices):
    BAKED = "BAKED"
    FRIED = "FRIED"
    BOILED = "BOILED"
    STEWED = "STEWED"
    GRILLED = "GRILLED"
    STEAMED = "STEAMED"
    RAW = "RAW"
    OTHER = "OTHER"


class Recipe(models.Model):
    title = models.CharField(max_length=200)
    instructions = models.TextField()
    cooking_method = models.CharField(max_length=20, choices=CookingMethod)
    ingredients = models.ManyToManyField(
        Ingredient,
        through="RecipeIngredient",
        related_name="recipes",
    )
    cover_image = models.ImageField(upload_to="recipes/covers/", blank=True)

    def __str__(self):
        return self.title


class RecipeIngredient(models.Model):
    recipe = models.ForeignKey(Recipe, on_delete=models.CASCADE)
    # PROTECT: an ingredient used in any recipe can't be deleted
    ingredient = models.ForeignKey(Ingredient, on_delete=models.PROTECT)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["recipe", "ingredient"],
                name="unique_recipe_ingredient",
            ),
        ]

    def __str__(self):
        return f"{self.recipe}: {self.ingredient}"


class RecipeImage(models.Model):
    recipe = models.ForeignKey(
        Recipe,
        on_delete=models.CASCADE,
        related_name="images",
    )
    image = models.ImageField(upload_to="recipes/images/")

    def __str__(self):
        return self.image.name


class RecipeLink(BaseLink):
    recipe = models.ForeignKey(
        Recipe,
        on_delete=models.CASCADE,
        related_name="links",
    )


class RecipeReview(BaseReview):
    recipe = models.ForeignKey(
        Recipe,
        on_delete=models.CASCADE,
        related_name="reviews",
    )

    class Meta(BaseReview.Meta):
        constraints = [
            models.UniqueConstraint(
                fields=["recipe", "author"],
                name="unique_recipe_review_author",
            ),
        ]


class RecipeComment(models.Model):
    recipe = models.ForeignKey(
        Recipe,
        on_delete=models.CASCADE,
        related_name="comments",
    )
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="+",
    )
    text = models.TextField(max_length=2000)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self):
        return f"{self.author} on {self.recipe}"


class ImportStatus(models.TextChoices):
    PENDING = "PENDING"
    SUCCESS = "SUCCESS"
    FAILED = "FAILED"


class RecipeImport(models.Model):
    """An Instagram reel sent to Octo to be parsed into a recipe. Octo answers later on the webhook (or the refresh
    endpoint asks it); a successful result creates the recipe."""

    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="+",
    )
    url = models.URLField(max_length=500)
    octo_job_id = models.UUIDField(unique=True)
    status = models.CharField(
        max_length=10,
        choices=ImportStatus,
        default=ImportStatus.PENDING,
    )
    error = models.TextField(blank=True)
    # Parsed ingredient names that match no Ingredient; they stay only in the recipe's instructions
    unmatched_ingredients = models.JSONField(default=list, blank=True)
    # SET_NULL: deleting the recipe keeps the import's history, and the reel can be imported again
    recipe = models.ForeignKey(
        Recipe,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self):
        return f"{self.url} ({self.status})"
