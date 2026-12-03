from rest_framework.routers import SimpleRouter

from recipes.views import IngredientViewSet, RecipeImportViewSet, RecipeViewSet

router = SimpleRouter()
router.register(
    "recipes",
    RecipeViewSet,
    basename="recipe",
)
router.register(
    "ingredients",
    IngredientViewSet,
    basename="ingredient",
)
router.register(
    "recipe-imports",
    RecipeImportViewSet,
    basename="recipe-import",
)

urlpatterns = router.urls
