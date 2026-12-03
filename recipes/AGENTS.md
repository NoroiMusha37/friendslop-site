# recipes

## Purpose

Recipes and ingredients: the recipes API (`/api/v1/recipes/`), the ingredients API (`/api/v1/ingredients/`) and recipe imports from Instagram reels through Octo (`/api/v1/recipe-imports/`).

## Ownership

- `models.py`: `Ingredient`, `IngredientPair` (PMI score, smaller id first, only scores >= 0), `Recipe`, `RecipeIngredient`, `RecipeImage`, `RecipeLink`, `RecipeReview`, `RecipeComment`, `RecipeImport` (+ `ImportStatus`)
- `views.py`, `urls.py`, `serializers.py`: recipe CRUD, gallery images, comments (plus links and reviews through the `common` mixins), ingredient search / add / delete
- `filters.py`: recipe filters, search and rating sort; the ingredient type-ahead search
- `recipenlg.py` + `management/commands/import_recipenlg.py`: the RecipeNLG import (ingredients + pair scores)
- `recipenlg_names.csv`: hand-reviewed RecipeNLG name -> ingredient (empty = junk)
- `randomizers.py` + `schemas.py`: the food randomizer (NAIVE / SMART) and its query parameters, served at `/api/v1/ingredients/random/`
- `octo.py`: Octo client (`submit`, `get_job`) and its `OctoError` (503); `schemas.py` holds Octo's reply shapes
- `imports.py`: starting an import (409 `ImportConflict`), applying Octo's result once and mapping it to a `Recipe`
- `RecipeImportViewSet` in `views.py`: imports list / detail / create, `refresh`, and the signed `webhook` action
- `signals.py`: deletes image files from disk when recipes or images go away
- `admin.py`: Django admin pages; comments are view-and-delete only there

## Local Contracts

- Images: at most 5 MB, HEIC refused with a clear message; replaced or deleted images are removed from disk after the transaction commits
- Ingredient names typed by hand get basic cleanup (`clean_ingredient_name`: lowercase, trimmed, single spaces), in the API and the Django admin
- An ingredient used in a recipe can't be deleted (the database protects it; the API answers 409)
- RecipeNLG dataset: `data/RecipeNLG_dataset.csv` (Kaggle mirror `paultimothymooney/recipenlg`, 2.14 GB, 2,231,142 recipes; the official site is down). Stored locally only, never committed. Import: `docker compose run --rm web python manage.py import_recipenlg /app/data/RecipeNLG_dataset.csv` (~3 min, ~300 MB); re-running replaces pairs and keeps ingredients
- Octo (separate repo, runs on the host) is reached at `OCTO_BASE_URL` (`host.docker.internal` from the container) and calls back `OCTO_CALLBACK_URL`. The webhook verifies the signature on `request.body` before parsing, answers 404 for unknown jobs so Octo retries, and applies each job once under `select_for_update`
- Imported ingredients match existing ones by exact cleaned name only; never create ingredients from Octo's names
- Tests never call Octo: they use the `octo` fixture in `recipes/tests/test_imports.py`
- Only names listed in `recipenlg_names.csv` are imported. To add or fix one, edit a row; an ingredient must not itself be a name that maps elsewhere (a test checks this)

## Work Guidance

## Verification

- `docker compose run --rm web pytest recipes`

## Child DOX Index

None.
