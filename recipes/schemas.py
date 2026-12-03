from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, ValidationInfo, field_validator
from pydantic_core import PydanticCustomError


class RandomIngredientsQuery(BaseModel):
    """Query parameters of `GET /ingredients/random/`."""

    mode: Literal["naive", "smart"]
    size: int = Field(5, ge=2, le=20)
    include: list[int] = []

    @field_validator("include", mode="before")
    @classmethod
    def split_ids(cls, value):
        # Comes as "12,40,7" in the URL
        return [part for part in value.split(",") if part.strip()] if isinstance(value, str) else value

    @field_validator("include")
    @classmethod
    def at_most_size(cls, value: list[int], info: ValidationInfo) -> list[int]:
        value = list(dict.fromkeys(value))  # an id given twice counts once
        if "size" in info.data and len(value) > info.data["size"]:
            raise PydanticCustomError("too_many", "More ingredients to include than `size`.")
        return value


class OctoIngredient(BaseModel):
    name: str
    quantity: float | str | None = None  # a number, a phrase ("to taste") or nothing
    unit: str | None = None
    notes: str | None = None


class OctoTemperature(BaseModel):
    value: float
    unit: Literal["C", "F"]


class OctoStep(BaseModel):
    order: int
    instruction: str
    temperature: OctoTemperature | None = None
    duration_min: float | None = None


class OctoRecipe(BaseModel):
    """A recipe parsed by Octo (its `Recipe` schema); every field can be empty."""

    title: str | None = None
    servings: int | None = None
    ingredients: list[OctoIngredient] = []
    steps: list[OctoStep] = []
    cooking_methods: list[str] = []
    equipment: list[str] = []
    total_time_min: float | None = None


class OctoResult(BaseModel):
    """The state of an Octo job, as `GET /api/recipes/parse/{job_id}` returns it."""

    status: Literal["pending", "in_process", "success", "failed"]
    recipe: OctoRecipe | None = None
    error: str | None = None


class OctoWebhook(OctoResult):
    """Body of the webhook Octo POSTs when a job ends (only the fields we use)."""

    job_id: UUID


class OctoAccepted(BaseModel):
    """Octo's answer to `POST /api/recipes/parse`."""

    job_id: UUID
