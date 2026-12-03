import logging
import random

from django.conf import settings
from django.db import transaction
from django.db.models import Count, ProtectedError
from django.shortcuts import get_object_or_404
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_view, inline_serializer
from pydantic import ValidationError as PydanticValidationError
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response

from accounts.permissions import IsAdmin, IsAdminOrReadOnly, IsAuthorOrAdmin, IsRegularUser
from common.query import parse_query
from common.ratings import with_combined_rating
from common.views import LinksMixin, ReviewsMixin
from common.webhooks import has_valid_signature
from recipes.filters import IngredientFilter, RecipeFilter
from recipes.imports import ImportConflict, apply_result, refresh_import, start_import
from recipes.models import Ingredient, Recipe, RecipeComment, RecipeImage, RecipeImport
from recipes.randomizers import naive, smart
from recipes.schemas import OctoWebhook, RandomIngredientsQuery
from recipes.serializers import (
    AddImagesSerializer,
    IngredientSerializer,
    RecipeCommentSerializer,
    RecipeCreateSerializer,
    RecipeDetailSerializer,
    RecipeImageSerializer,
    RecipeImportSerializer,
    RecipeListSerializer,
    RecipeWriteSerializer,
)

logger = logging.getLogger(__name__)


# Create and edit take the write fields but answer with the full recipe; this tells the API docs
@extend_schema_view(
    create=extend_schema(responses={201: RecipeDetailSerializer}),
    partial_update=extend_schema(responses=RecipeDetailSerializer),
)
class RecipeViewSet(LinksMixin, ReviewsMixin, viewsets.ModelViewSet):
    permission_classes = [IsAdminOrReadOnly]
    filterset_class = RecipeFilter
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]

    def get_queryset(self):
        queryset = with_combined_rating(
            Recipe.objects.prefetch_related("reviews__author"),
        )
        if self.action == "list":
            return queryset
        return queryset.annotate(comment_count=Count("comments", distinct=True)).prefetch_related(
            "ingredients",
            "images",
            "links",
        )

    def get_permissions(self):
        if self.action == "add_comment":
            return [IsRegularUser()]
        if self.action == "delete_comment":
            return [IsAuthorOrAdmin()]
        return super().get_permissions()

    def filter_queryset(self, queryset):
        queryset = super().filter_queryset(queryset)
        if self.action != "list" or "ordering" in self.request.query_params:
            return queryset
        # Default order: search relevance first (if searching), then newest
        if "search" in self.request.query_params:
            return queryset.order_by("search_priority", "-id")
        return queryset.order_by("-id")

    def get_serializer_class(self):
        if self.action == "list":
            return RecipeListSerializer
        if self.action == "create":
            return RecipeCreateSerializer
        if self.action == "partial_update":
            return RecipeWriteSerializer
        return RecipeDetailSerializer

    def _detail_response(self, recipe, status_code):
        recipe = self.get_queryset().get(pk=recipe.pk)
        return Response(
            RecipeDetailSerializer(recipe, context=self.get_serializer_context()).data,
            status=status_code,
        )

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return self._detail_response(serializer.save(), status.HTTP_201_CREATED)

    def partial_update(self, request, *args, **kwargs):
        serializer = self.get_serializer(
            self.get_object(),
            data=request.data,
            partial=True,
        )
        serializer.is_valid(raise_exception=True)
        return self._detail_response(serializer.save(), status.HTTP_200_OK)

    @extend_schema(
        request={"multipart/form-data": AddImagesSerializer},
        responses={201: RecipeImageSerializer(many=True)},
    )
    @action(
        detail=True,
        methods=["post"],
        url_path="images",
        parser_classes=[MultiPartParser],
    )
    def add_images(self, request, pk=None):
        recipe = self.get_object()
        serializer = AddImagesSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        images = []
        try:
            with transaction.atomic():
                for file in serializer.validated_data["images"]:
                    image = RecipeImage(recipe=recipe, image=file)
                    images.append(image)  # tracked before saving, so a half-saved one is cleaned up too
                    image.save()
        except Exception:
            for image in images:
                image.image.delete(save=False)
            raise
        data = RecipeImageSerializer(
            images,
            many=True,
            context=self.get_serializer_context(),
        ).data
        return Response(data, status=status.HTTP_201_CREATED)

    @extend_schema(request=None, responses={204: None})
    @action(
        detail=True,
        methods=["delete"],
        url_path=r"images/(?P<image_id>\d+)",
    )
    def delete_image(self, request, pk=None, image_id=None):
        # The file itself is removed by the post_delete handler in recipes/signals.py
        get_object_or_404(self.get_object().images, pk=image_id).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

    @extend_schema(responses=RecipeCommentSerializer(many=True))
    @action(
        detail=True,
        methods=["get"],
        url_path="comments",
    )
    def comments(self, request, pk=None):
        comments = self.get_object().comments.select_related("author")
        return Response(RecipeCommentSerializer(comments, many=True).data)

    @extend_schema(
        request=RecipeCommentSerializer,
        responses={201: RecipeCommentSerializer},
    )
    @comments.mapping.post
    def add_comment(self, request, pk=None):
        serializer = RecipeCommentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        comment = serializer.save(recipe=self.get_object(), author=request.user)
        return Response(
            RecipeCommentSerializer(comment).data,
            status=status.HTTP_201_CREATED,
        )

    @extend_schema(request=None, responses={204: None})
    @action(
        detail=True,
        methods=["delete"],
        url_path=r"comments/(?P<comment_id>\d+)",
    )
    def delete_comment(self, request, pk=None, comment_id=None):
        comment = get_object_or_404(RecipeComment, pk=comment_id, recipe_id=pk)
        self.check_object_permissions(request, comment)
        comment.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class IngredientViewSet(
    mixins.ListModelMixin,
    mixins.CreateModelMixin,
    mixins.DestroyModelMixin,
    viewsets.GenericViewSet,
):
    """Search for the recipe form (`?search=`), adding missing ingredients, deleting unused ones, food randomizer."""

    queryset = Ingredient.objects.all()
    serializer_class = IngredientSerializer
    permission_classes = [IsAdminOrReadOnly]
    filterset_class = IngredientFilter

    def get_permissions(self):
        if self.action == "random_ingredients":
            return [IsAdmin()]
        return super().get_permissions()

    def filter_queryset(self, queryset):
        if self.action != "list":
            return queryset
        return super().filter_queryset(queryset)

    def destroy(self, request, *args, **kwargs):
        try:
            self.get_object().delete()
        except ProtectedError as e:
            return Response(
                {"detail": f"This ingredient is used in {len(e.protected_objects)} recipe(s)."},
                status=status.HTTP_409_CONFLICT,
            )
        return Response(status=status.HTTP_204_NO_CONTENT)

    @extend_schema(
        parameters=[
            OpenApiParameter("mode", str, enum=["naive", "smart"], required=True),
            OpenApiParameter("size", int, description="2-20, default 5; counts the included ingredients"),
            OpenApiParameter("include", str, description="ingredient ids to start from, e.g. `12,40,7`"),
        ],
        responses=inline_serializer("RandomIngredients", {"ingredients": IngredientSerializer(many=True)}),
    )
    @action(
        detail=False,
        methods=["get"],
        url_path="random",
        url_name="random",
    )
    def random_ingredients(self, request):
        query = parse_query(RandomIngredientsQuery, request)
        found = Ingredient.objects.in_bulk(query.include)

        if unknown := [i for i in query.include if i not in found]:
            raise serializers.ValidationError({"include": [f"Unknown ingredient ids: {unknown}."]})

        pick = naive if query.mode == "naive" else smart
        ids = pick(query.size, query.include, random.Random())
        by_id = Ingredient.objects.in_bulk(ids)
        return Response({"ingredients": IngredientSerializer([by_id[i] for i in ids], many=True).data})


class RecipeImportViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.CreateModelMixin,
    viewsets.GenericViewSet,
):
    """Recipes imported from Instagram reels through Octo; the recipe is created when Octo's result arrives."""

    queryset = RecipeImport.objects.select_related("author")
    serializer_class = RecipeImportSerializer
    permission_classes = [IsAdmin]
    lookup_value_regex = r"\d+"  # keeps `webhook/` from being read as an id

    @extend_schema(
        responses={
            201: RecipeImportSerializer,
            409: inline_serializer(
                "RecipeImportConflict",
                {
                    "detail": serializers.CharField(),
                    "recipe_id": serializers.IntegerField(required=False),
                    "import_id": serializers.IntegerField(required=False),
                },
            ),
        },
    )
    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            recipe_import = start_import(request.user, serializer.validated_data["url"])
        except ImportConflict as e:
            return Response(e.data, status=status.HTTP_409_CONFLICT)
        return Response(self.get_serializer(recipe_import).data, status=status.HTTP_201_CREATED)

    @extend_schema(request=None, responses=RecipeImportSerializer)
    @action(detail=True, methods=["post"])
    def refresh(self, request, pk=None):
        recipe_import = refresh_import(self.get_object())
        return Response(self.get_serializer(recipe_import).data)

    @extend_schema(request=OctoWebhook, responses={204: None})
    @action(
        detail=False,
        methods=["post"],
        authentication_classes=[],
        permission_classes=[],
    )
    def webhook(self, request):
        """Called by Octo, not by people: the HMAC signature of the raw body proves the sender."""
        if not has_valid_signature(
            request.body,
            request.headers.get("X-Octo-Signature", ""),
            settings.OCTO_WEBHOOK_SECRET,
        ):
            logger.warning("Octo webhook with a bad signature from %s", request.META.get("REMOTE_ADDR"))
            return Response(status=status.HTTP_401_UNAUTHORIZED)
        try:
            payload = OctoWebhook.model_validate_json(request.body)
        except PydanticValidationError:
            return Response(status=status.HTTP_400_BAD_REQUEST)
        if apply_result(payload.job_id, payload) is None:
            # Not saved yet (the import is stored after Octo accepts it) or unknown: Octo retries on non-2xx
            logger.warning("Octo webhook for unknown job %s", payload.job_id)
            return Response(status=status.HTTP_404_NOT_FOUND)
        return Response(status=status.HTTP_204_NO_CONTENT)
