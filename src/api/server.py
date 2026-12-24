"""FastAPI server for the Nutrition Agent meal planning pipeline."""

import json
import logging
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional

# Load repo-root `.env` when present (same behavior as `src.cli`). Uvicorn does not do this
# automatically, so without this block only the CLI would see LLM_API_KEY / USDA_API_KEY.
_ROOT = Path(__file__).resolve().parent.parent.parent
_env_file = _ROOT / ".env"
if _env_file.exists():
    for line in _env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, _, v = line.partition("=")
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))

import uvicorn
from fastapi import FastAPI, HTTPException, Path as FastApiPath, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError, constr, model_validator
from dataclasses import asdict, dataclass, fields as dc_fields, replace

from src.ingestion.nutrient_mapper import MappedNutrition, NutrientMapper
from src.ingestion.ingredient_cache import CachedIngredientLookup
from src.ingestion.usda_client import DataType, USDAClient, USDALookupError

from src.data_layer.exceptions import IngredientNotFoundError
from src.data_layer.macro_targets import MacroTargetsError, validate_macro_targets
from src.data_layer.models import (
    UserProfile,
    Recipe as DataRecipe,
    Ingredient as DataIngredient,
    MicronutrientProfile,
)
from src.data_layer.recipe_db import RecipeDB
from src.data_layer.upper_limits import (
    DEFAULT_MICRONUTRIENT_WEEKLY_MIN_FRACTION,
    Demographic,
    default_micronutrient_goals,
    default_micronutrient_left_out,
    upper_limits,
    upper_limits_for,
)
from src.data_layer import user_data
from src.data_layer.nutrition_db import NutritionDB
from src.data_layer.meal_prep import MealPrepBatchRepository
from src.providers.local_provider import LocalIngredientProvider
from src.providers.summary_hybrid_provider import SummaryHybridIngredientProvider
from src.nutrition.calculator import NutritionCalculator
from src.planning.converters import convert_recipes, convert_profile, extract_ingredient_names
from src.planning.planner import plan_meals
from src.planning.orchestrator import (
    LLMPlanningModeError,
    apply_persisted_pins_to_profile,
    build_plan_request_from_profile,
    build_planned_meal_metadata_index,
    hydrate_parity_plan_context,
    plan_with_llm_feedback,
    planning_batch_locks_from_batches,
)
from src.planning.phase0_models import PlanningRecipe, PlanningUserProfile
from src.output.formatters import format_result_json
from src.api.failure_explanations import attach_failure_explanations
from src.providers.api_provider import APIIngredientProvider
from src.config.llm_settings import load_llm_settings
from src.api.error_mapping import map_exception_to_api_error
from src.api.error_mapping import ApiContractError, RECIPE_NOT_FOUND
from src.api.recipe_sync import (
    RecipeSyncItem,
    RecipeSyncRequest,
    RecipeSyncResponse,
    atomic_upsert_recipes_by_id,
)
from src.llm.client import LLMClient
from src.llm.constraint_parser import PlannerConfigParsingError, parse_nl_config
from src.llm.pipeline import generate_validate_persist_recipes
from src.llm.ingredient_matcher import (
    IngredientMatchingError,
    match_ingredient_queries,
    validate_matches,
)
from src.llm.schemas import BudgetLevel, DietaryFlag, PrepTimeBucket, PlannerConfigJson, RecipeTagsJson
from src.data_layer.user_profile import (
    clear_all_profile_pins,
    clear_profile_pin,
    load_normalized_profile_schedule_days,
    load_profile_pins,
    persist_profile_schedule_days,
    upsert_profile_pin,
    planner_config_interpretation_report,
    user_profile_from_planner_config,
)
from src.models.legacy_schedule_migration import (
    canonical_day_to_meal_only_legacy_dict,
    legacy_schedule_dict_to_schedule_days,
    merge_schedule_warnings_into_result,
    schedule_days_to_meal_only_legacy_dict,
)
from src.models.schedule import DaySchedule, validate_day_schedule
from src.llm.tag_filtering_service import apply_tag_filtering
from src.llm.recipe_tagger import tag_recipes
from src.llm.tag_repository import load_recipe_tags
from src.llm.tag_repository import load_canonical_recipe_tag_slugs
from src.llm.tag_repository import load_hard_eligible_recipe_tag_slugs
from src.llm.tag_repository import upsert_recipe_tags
from src.api.tag_routes import router as tag_router
from src.api.meal_prep_routes import router as meal_prep_router


# User-writable stores resolve through MACROVA_DATA_DIR (Sprint 2 BE-22); unset -> repo paths.
recipes_path = user_data.recipes_path()
# Q2(d): committed ingredient table (draft, pending review) is the default local nutrition source (§4.4).
ingredients_path = "data/reference/ingredient_nutrition.json"
DEFAULT_INGREDIENTS_PATH = ingredients_path
DEFAULT_TAG_PATH = user_data.recipe_tags_path()

app = FastAPI(title="Nutrition Agent API")
app.include_router(tag_router, prefix="/api/v1")
app.include_router(meal_prep_router, prefix="/api/v1")
logger = logging.getLogger(__name__)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Local development
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(RequestValidationError)
async def _request_validation_exception_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    # Per contract: structured 400 instead of FastAPI's default 422.
    return JSONResponse(
        status_code=400,
        content={"error": {"code": "INVALID_REQUEST", "message": "Invalid request schema."}},
    )


class ApiErrorBody(BaseModel):
    """Structured API error payload (``{"error": {...}}``)."""

    code: str
    message: str
    details: Optional[Dict[str, Any]] = None


class ApiErrorResponse(BaseModel):
    error: ApiErrorBody


#: Error responses shared by the recipe save routes (sync, create, update).
RECIPE_SAVE_ERROR_RESPONSES: Dict[Any, Dict[str, Any]] = {
    400: {
        "model": ApiErrorResponse,
        "description": (
            "UNIT_NOT_CONVERTIBLE (create/update): a line's unit has no gram conversion "
            "(not a mass unit, not on the ingredient record, no line grams_per_unit). "
            "INGREDIENT_UNRESOLVED (create/update): a line's ingredient isn't in the local "
            "ingredient table. Both carry details {ingredient, unit}; sync instead skips "
            "the item and reports '<recipe id>: <CODE>: <message>' in errors. "
            "INVALID_REQUEST: schema validation (e.g. cuisine outside the vocabulary; "
            "whole request, sync too), or (create/update) a sent dietary flag an "
            "ingredient line contradicts, e.g. 'vegan' with honey; sync instead skips "
            "that item and reports '<recipe id>: INVALID_REQUEST: <message>' in errors."
        ),
    },
    422: {
        "model": ApiErrorResponse,
        "description": (
            "INGREDIENT_QUANTITY_REQUIRED: a nutrient-bearing ingredient was sent as "
            "'to taste'; details.ingredient names it. Only seasonings (salt, water, "
            "spices, herbs) may be 'to taste'."
        ),
    },
}


class PlanRequest(BaseModel):
    daily_calories: int
    daily_protein_g: float
    daily_fat_g_min: float
    daily_fat_g_max: float
    # Canonical per-day schedule (preferred). When set, must have length == ``days``.
    schedule_days: Optional[List[DaySchedule]] = None
    # Deprecated: ``"HH:MM"`` -> busyness (1–4) or 0 for workout time; use ``schedule_days``.
    schedule: Optional[Dict[str, int]] = None
    # Deprecated alias for ``schedule`` (same semantics).
    legacy_schedule: Optional[Dict[str, int]] = None
    liked_foods: List[str] = Field(default_factory=list)
    disliked_foods: List[str] = Field(default_factory=list)
    allergies: List[str] = Field(default_factory=list)
    days: int = Field(default=1, ge=1, le=7)
    ingredient_source: str = Field(default="local", pattern="^(local|api)$")
    micronutrient_goals: Optional[Dict[str, float]] = None
    micronutrient_weekly_min_fraction: float = Field(default=1.0, gt=0.0, le=1.0)
    micronutrient_must_meet: List[str] = Field(
        default_factory=list,
        description=(
            "Nutrient keys from micronutrient_goals (e.g. 'iron_mg') the plan must reach: the "
            "total over the plan is at least goal × days × micronutrient_weekly_min_fraction, "
            "or the plan fails with FM-4. Every other goal is soft: the planner aims for it and "
            "reports a shortfall in warnings.micronutrient_soft_deficit, but never fails "
            "because of it. Each key needs a goal above 0."
        ),
    )
    # HC-5 hard daily ceiling. May be below daily_calories; the planner reports FM-2.
    max_daily_calories: Optional[int] = Field(default=None, gt=0)
    # Daily upper limits (BE-17). Unset => no ULs (unchanged behavior).
    demographic: Optional[Demographic] = Field(
        default=None,
        description=(
            "Optional demographic whose daily upper limits (ULs) the planner enforces per day "
            "(data/reference/ul_by_demographic.json). Omit for no ULs. Does not set "
            "micronutrient goals."
        ),
    )

    # Optional tag-based recipe pool filtering (deterministic).
    cuisine: Optional[List[str]] = None
    cost_level: Optional[BudgetLevel] = None
    prep_time_bucket: Optional[PrepTimeBucket] = None
    dietary_flags: Optional[List[DietaryFlag]] = None
    recipe_tags_path: Optional[str] = None

    # Planner behavior selection:
    # - `deterministic`: never call the LLM planner feedback loop
    # - `assisted`: use the LLM feedback loop using normal cache behavior
    # - `assisted_cached`: deterministic strict mode on cache miss
    # - `assisted_live`: bypass feedback cache and generate drafts live
    planning_mode: Optional[
        Literal["deterministic", "assisted", "assisted_cached", "assisted_live"]
    ] = None

    # When set, restrict the in-memory recipe pool to this id subset (Planner parity).
    recipe_ids: Optional[List[str]] = None

    @model_validator(mode="after")
    def _must_meet_has_goals(self) -> "PlanRequest":
        goals = self.micronutrient_goals or {}
        missing = sorted({k for k in self.micronutrient_must_meet if goals.get(k, 0) <= 0})
        if missing:
            raise ValueError(
                "micronutrient_must_meet needs a goal above 0 in micronutrient_goals for: "
                + ", ".join(missing)
            )
        return self

    @model_validator(mode="before")
    @classmethod
    def _merge_legacy_schedule(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        if data.get("schedule_days") is not None:
            return data
        leg = data.get("legacy_schedule")
        sch = data.get("schedule")
        if leg is not None and sch is not None:
            raise ValueError("Provide only one of schedule and legacy_schedule")
        if leg is not None:
            out = {**data, "schedule": leg}
            out.pop("legacy_schedule", None)
            return out
        return data

    @model_validator(mode="after")
    def _schedule_contract(self) -> "PlanRequest":
        if self.schedule_days is not None:
            if len(self.schedule_days) != self.days:
                raise ValueError(
                    f"schedule_days length ({len(self.schedule_days)}) must equal days ({self.days})"
                )
            for i, d in enumerate(self.schedule_days):
                if d.day_index != i + 1:
                    raise ValueError(
                        f"schedule_days[{i}].day_index must be {i + 1}, got {d.day_index}"
                    )
                validate_day_schedule(d)
            return self
        if self.schedule is None:
            raise ValueError("Provide schedule_days or schedule (legacy)")
        return self


class PlanFromTextRequest(BaseModel):
    prompt: str = Field(..., min_length=1)
    ingredient_source: str = Field(default="local", pattern="^(local|api)$")

    # Optional tag-based recipe pool filtering overrides.
    cuisine: Optional[List[str]] = None
    cost_level: Optional[BudgetLevel] = None
    prep_time_bucket: Optional[PrepTimeBucket] = None
    dietary_flags: Optional[List[DietaryFlag]] = None
    recipe_tags_path: Optional[str] = None

    # Planner behavior selection parity with `/api/plan`.
    planning_mode: Optional[
        Literal["deterministic", "assisted", "assisted_cached", "assisted_live"]
    ] = None

    # Daily upper limits (BE-17). Unset => no ULs (unchanged behavior).
    demographic: Optional[Demographic] = Field(
        default=None,
        description=(
            "Optional demographic whose daily upper limits (ULs) the planner enforces per day "
            "(data/reference/ul_by_demographic.json). Omit for no ULs. Does not set "
            "micronutrient goals."
        ),
    )


class ProfileScheduleWriteResponse(BaseModel):
    schedule_days: List[Dict[str, Any]]


class ProfilePinUpsertRequest(BaseModel):
    recipe_id: constr(strip_whitespace=True, min_length=1)  # type: ignore[valid-type]


class ProfilePinDto(BaseModel):
    day_index: int = Field(..., ge=0)
    slot_index: int = Field(..., ge=0)
    recipe_id: str


class ProfilePinListResponse(BaseModel):
    pins: List[ProfilePinDto]


class ProfilePinUpsertResponse(BaseModel):
    pin: ProfilePinDto


class ProfilePinDeleteResponse(BaseModel):
    deleted: bool
    pin: Optional[ProfilePinDto] = None


class ProfilePinsClearResponse(BaseModel):
    cleared_count: int


class PlannedMeal(BaseModel):
    model_config = ConfigDict(extra="allow")

    recipe_id: Optional[str] = None
    name: Optional[str] = None
    meal_type: Optional[str] = None
    meal_type_match: Optional[bool] = None
    slot_index: Optional[int] = None
    source: Optional[
        Literal["meal_prep_batch", "pinned_assignment", "planner"]
    ] = None
    batch_id: Optional[str] = None
    servings: Optional[float] = None


class DailyPlan(BaseModel):
    model_config = ConfigDict(extra="allow")

    day: int
    meals: List[PlannedMeal] = Field(default_factory=list)
    totals: Optional[Dict[str, Any]] = None


class RecipeDetailResponse(BaseModel):
    model_config = ConfigDict(extra="allow")

    id: str
    name: str
    servings: int
    default_servings: int
    cooking_time_minutes: int
    instructions: List[str]
    ingredients: List[Dict[str, Any]]
    tag_slugs_by_type: Dict[str, List[str]] = Field(default_factory=dict)
    is_meal_prep_capable: bool
    cuisine: Optional[str] = Field(
        default=None,
        description="The recipe's cuisine from its tag store entry; null when the recipe has no entry.",
    )
    cost_level: Optional[str] = Field(
        default=None,
        description="The recipe's cost level from its tag store entry; null when the recipe has no entry.",
    )
    dietary_flags: Optional[List[str]] = Field(
        default=None,
        description="The recipe's dietary flags from its tag store entry; null when the recipe has no entry.",
    )


class StarterRecipe(BaseModel):
    """One recipe of the optional starter pack (Sprint 2 BE-22)."""

    id: str
    name: str
    cooking_time_minutes: int
    calories_per_serving: Optional[float] = Field(
        default=None, description="Null when an ingredient doesn't resolve (see unresolved)."
    )
    protein_g_per_serving: Optional[float] = None
    tag_slugs_by_type: Dict[str, List[str]] = Field(default_factory=dict)
    ready_for_planning: bool = Field(
        description="False when an ingredient or unit doesn't resolve; the planner would drop it."
    )
    unresolved: List[str] = Field(default_factory=list)


class StarterRecipesResponse(BaseModel):
    recipes: List[StarterRecipe]


class StarterImportRequest(BaseModel):
    recipe_ids: List[str] = Field(..., description="Starter recipe ids to copy into the user's pool.")


class StarterImportSkipped(BaseModel):
    id: str
    reason: Literal["already_in_pool", "not_a_starter_recipe"]


class StarterImportResponse(BaseModel):
    imported: List[str]
    skipped: List[StarterImportSkipped]


class MicronutrientDefaultsResponse(BaseModel):
    """The new-user default micronutrient goals for one demographic (Sprint 2 BE-20, D-A).

    Read-only. Derived from ``src/data_layer/upper_limits.py``, the one definition the MCP
    server also applies. ``/api/v1/plan`` never applies it: a plan request without
    ``micronutrient_goals`` still plans with no floors.
    """

    demographic: Demographic = Field(..., description="The demographic these defaults are for.")
    micronutrient_goals: Dict[str, float] = Field(
        ...,
        description=(
            "Default daily goals, nutrient key (e.g. 'vitamin_c_mg') -> daily amount: the "
            "demographic's daily RDIs (data/reference/rdi_by_demographic.json) minus the "
            "nutrients in left_out. Send them (edited or not) as PlanRequest.micronutrient_goals."
        ),
    )
    left_out: List[str] = Field(
        ...,
        description=(
            "Nutrient keys the default leaves out because the bundled sample recipes can't "
            "meet them at the full weekly target, in reference-table order. A user may still "
            "add them back as goals."
        ),
    )
    upper_limits: Dict[str, float] = Field(
        ...,
        description=(
            "Daily upper limits the planner enforces for this demographic, nutrient key -> daily "
            "amount (data/reference/ul_by_demographic.json). A nutrient without one is absent. "
            "A must-meet goal can't be met when τ × goal is above its limit."
        ),
    )
    micronutrient_weekly_min_fraction: float = Field(
        ...,
        description=(
            "Default τ: the fraction of each must-meet weekly goal a plan has to reach "
            "(PlanRequest.micronutrient_weekly_min_fraction)."
        ),
    )


class PlanFailure(BaseModel):
    code: Literal[
        "FM-1",
        "FM-2",
        "FM-3",
        "FM-4",
        "FM-5",
        "FM-TAG-EMPTY",
        "FM-BATCH-CONFLICT",
        "FM-MACRO-INFEASIBLE",
    ]
    message: str
    day_index: Optional[int] = None
    slot_index: Optional[int] = None
    slot_id: Optional[str] = None
    date: Optional[str] = None
    details: Dict[str, Any] = Field(default_factory=dict)
    fix_hint: Optional[str] = None
    # Plain-language text from src/api/failure_explanations.py.
    explanation: Optional[str] = None
    fix: Optional[str] = None
    cause: Optional[str] = None


class PlanRecipeGap(BaseModel):
    per_meal_calories: Optional[float] = None
    per_meal_protein_g: Optional[float] = None
    per_meal_fat_g_max: Optional[float] = None
    per_meal_carbs_g: Optional[float] = None
    cook_time_cap_minutes: Optional[int] = None
    excluded_ingredients: List[str] = Field(default_factory=list)
    nutrient_min_per_recipe: Dict[str, float] = Field(default_factory=dict)
    meal_types: List[str] = Field(default_factory=list)
    slots: List[List[int]] = Field(default_factory=list)


class PlanFailureCause(BaseModel):
    cause: Optional[str] = None
    recipe_could_help: bool
    recipe_gap: Optional[PlanRecipeGap] = None


class PlanReport(BaseModel):
    model_config = {"extra": "allow"}

    failures: List[PlanFailure] = Field(default_factory=list)
    failure_cause: Optional[PlanFailureCause] = None


class PlanResponse(BaseModel):
    model_config = ConfigDict(extra="allow")

    success: bool
    termination_code: str
    days: int
    daily_plans: List[DailyPlan]
    warnings: Dict[str, Any]
    report: PlanReport
    goals: Dict[str, Any]
    weekly_totals: Optional[Dict[str, Any]] = None
    plan_status: Literal["success", "partial", "failed"]
    plan_status_message: Optional[str] = None


def _normalize_tag_pref_value(value: Any) -> Any:
    """Normalize incoming tag preference values to plain JSON types.

    Keeps tag filtering deterministic and compatible with enum-backed
    Pydantic values.
    """

    if value is None:
        return None

    # Pydantic enums (BudgetLevel/PrepTimeBucket/DietaryFlag) expose `.value`.
    if hasattr(value, "value"):
        try:
            return getattr(value, "value")
        except Exception:
            pass

    return value


def _extract_tag_preferences(obj: Any) -> Dict[str, Any]:
    """Extract tag filter preferences from a request-like object.

    Returns an empty dict when no explicit preferences are provided.
    """

    cuisine = getattr(obj, "cuisine", None)
    cost_level = getattr(obj, "cost_level", None)
    prep_time_bucket = getattr(obj, "prep_time_bucket", None)
    dietary_flags = getattr(obj, "dietary_flags", None)

    # Treat "explicitly requested" as non-empty values only.
    preferences: Dict[str, Any] = {}
    if cuisine is not None:
        # Allow `cuisine` to be either a single string or a list of strings.
        if isinstance(cuisine, list) and cuisine:
            preferences["cuisine"] = [
                _normalize_tag_pref_value(v) for v in cuisine
            ]
        elif isinstance(cuisine, str) and cuisine.strip():
            preferences["cuisine"] = _normalize_tag_pref_value(cuisine)
        elif not isinstance(cuisine, list) and cuisine:
            preferences["cuisine"] = _normalize_tag_pref_value(cuisine)

    cost_level = _normalize_tag_pref_value(cost_level)
    if isinstance(cost_level, str) and cost_level.strip():
        preferences["cost_level"] = cost_level

    prep_time_bucket = _normalize_tag_pref_value(prep_time_bucket)
    if isinstance(prep_time_bucket, str) and prep_time_bucket.strip():
        preferences["prep_time_bucket"] = prep_time_bucket

    if dietary_flags is not None:
        # Allow single value or list of enum-backed values.
        if isinstance(dietary_flags, list) and dietary_flags:
            preferences["dietary_flags"] = [
                _normalize_tag_pref_value(v) for v in dietary_flags
            ]
        elif isinstance(dietary_flags, str) and dietary_flags.strip():
            preferences["dietary_flags"] = [_normalize_tag_pref_value(dietary_flags)]
        elif not isinstance(dietary_flags, list) and dietary_flags:
            preferences["dietary_flags"] = [_normalize_tag_pref_value(dietary_flags)]

    return preferences


def _apply_recipe_tag_filter_pre_convert(
    *,
    recipes: List[Any],
    request_like: Any,
    tag_path: Optional[str],
    protected_recipe_ids: Optional[List[str]] = None,
    tags_by_id: Optional[Dict[str, RecipeTagsJson]] = None,
) -> tuple[List[Any], Dict[str, Any]]:
    """Optionally filter recipes deterministically based on strict tag metadata.

    ``tags_by_id`` comes from the caller when given; otherwise it is loaded from ``tag_path``.
    """

    input_recipe_count = len(recipes)
    if input_recipe_count == 0:
        return (
            recipes,
            {
                "filter_applied": False,
                "input_recipe_count": 0,
                "output_recipe_count": 0,
            },
        )

    preferences = _extract_tag_preferences(request_like)
    filter_applied = bool(preferences)
    protected_ids = {str(rid) for rid in (protected_recipe_ids or []) if str(rid).strip()}
    if tags_by_id is None:
        tags_by_id = load_recipe_tags(tag_path) if filter_applied else {}
    guardrail_warnings: List[str] = []
    if filter_applied and not tags_by_id:
        msg = (
            "Tag filters were requested but canonical recipe tags are missing or empty; "
            "filtered recipe pool may be empty."
        )
        guardrail_warnings.append(msg)
        logger.warning("%s path=%s preferences=%s", msg, tag_path, preferences)

    filtered_recipes = apply_tag_filtering(
        recipes=list(recipes),
        tags_by_id=tags_by_id,
        preferences=preferences,
    )

    if protected_ids and filter_applied:
        filtered_ids = {str(getattr(recipe, "id", "")) for recipe in filtered_recipes}
        protected_recipes = [
            recipe
            for recipe in recipes
            if str(getattr(recipe, "id", "")) in protected_ids
            and str(getattr(recipe, "id", "")) not in filtered_ids
        ]
        filtered_recipes = list(filtered_recipes) + protected_recipes

    log_payload = {
        "filter_applied": filter_applied,
        "input_recipe_count": input_recipe_count,
        "output_recipe_count": len(filtered_recipes),
    }
    if protected_ids:
        log_payload["protected_recipe_count"] = len(protected_ids)
    if guardrail_warnings:
        log_payload["guardrail_warnings"] = guardrail_warnings
    return filtered_recipes, log_payload


def _merge_filter_warnings(
    out: Dict[str, Any],
    filter_log: Dict[str, Any],
) -> None:
    warnings = filter_log.get("guardrail_warnings")
    if not isinstance(warnings, list) or not warnings:
        return
    existing = out.get("warnings")
    if not isinstance(existing, dict):
        existing = {}
    existing_filter_warnings = list(existing.get("tag_filtering", []))
    for warning in warnings:
        text = str(warning).strip()
        if text and text not in existing_filter_warnings:
            existing_filter_warnings.append(text)
    if existing_filter_warnings:
        existing["tag_filtering"] = existing_filter_warnings
    out["warnings"] = existing


def _merge_exclusion_warnings(
    out: Dict[str, Any],
    user_profile: UserProfile,
    recipe_pool: List[Any],
) -> None:
    """Surface unmatched exclusion terms and unclassified pool ingredients."""
    from src.planning.allergens import exclusion_warning_messages

    pool_names: List[str] = []
    for recipe in recipe_pool:
        for ing in getattr(recipe, "ingredients", []) or []:
            name = getattr(ing, "name", None)
            if name:
                pool_names.append(str(name))
    messages = exclusion_warning_messages(
        user_profile.allergies,
        user_profile.disliked_foods,
        pool_names,
    )
    if not messages:
        return
    existing = out.get("warnings")
    if not isinstance(existing, dict):
        existing = {}
    prior = list(existing.get("exclusions", []))
    for msg in messages:
        if msg not in prior:
            prior.append(msg)
    existing["exclusions"] = prior
    out["warnings"] = existing


def _merge_nutrition_warnings(
    out: Dict[str, Any],
    unresolved_log: List[Dict[str, Any]],
) -> None:
    """Surface recipes dropped because ingredients could not be resolved (§4.4)."""
    if not unresolved_log:
        return
    existing = out.get("warnings")
    if not isinstance(existing, dict):
        existing = {}
    prior = list(existing.get("nutrition", []))
    for row in unresolved_log:
        recipe_id = row.get("recipe_id")
        names = row.get("unresolved_ingredients") or []
        msg = (
            f"Recipe {recipe_id!r} removed from the pool: unresolved ingredients "
            f"{list(names)}."
        )
        if msg not in prior:
            prior.append(msg)
    existing["nutrition"] = prior
    out["warnings"] = existing


def _attach_canonical_recipe_tags(
    recipe_pool: List[Any],
    canonical_tag_slugs_by_id: Dict[str, set[str]],
    hard_eligible_tag_slugs_by_id: Optional[Dict[str, set[str]]] = None,
) -> None:
    """Hydrate planner recipe objects with canonical tag slugs for BE-8."""
    for recipe in recipe_pool:
        recipe_id = getattr(recipe, "id", None)
        if recipe_id is None:
            continue
        setattr(recipe, "canonical_tag_slugs", set(canonical_tag_slugs_by_id.get(recipe_id, set())))
        if hard_eligible_tag_slugs_by_id is not None:
            setattr(
                recipe,
                "hard_eligible_tag_slugs",
                set(hard_eligible_tag_slugs_by_id.get(recipe_id, set())),
            )


def _filter_recipes_by_ids(
    recipes: List[Any],
    recipe_ids: Optional[List[str]],
) -> List[Any]:
    if recipe_ids is None:
        return recipes
    by_id = {getattr(r, "id", None): r for r in recipes}
    out: List[Any] = []
    for rid in recipe_ids:
        r = by_id.get(rid)
        if r is not None:
            out.append(r)
    return out


@dataclass
class PlanTagData:
    """The three views of ``recipe_tags.json`` that planning needs.

    The HTTP routes load it from disk (:func:`load_plan_tag_data`); a caller with
    its own recipes (the MCP server) builds it in memory.
    """

    tags_by_id: Dict[str, RecipeTagsJson]  # validated records, for the pool filter
    canonical_slugs_by_id: Dict[str, set[str]]  # all slugs, for scoring
    hard_eligible_slugs_by_id: Dict[str, set[str]]  # slugs allowed as required tags


def load_plan_tag_data(tag_path: str) -> PlanTagData:
    return PlanTagData(
        tags_by_id=load_recipe_tags(tag_path),
        canonical_slugs_by_id=load_canonical_recipe_tag_slugs(tag_path),
        hard_eligible_slugs_by_id=load_hard_eligible_recipe_tag_slugs(tag_path),
    )


@dataclass
class PlanInputs:
    """Everything the planner and the response formatter need for one request."""

    recipes: List[DataRecipe]  # after the tag filter
    recipe_pool: List[PlanningRecipe]
    recipe_by_id: Dict[str, PlanningRecipe]
    planning_profile: PlanningUserProfile
    filter_log: Dict[str, Any]
    nutrition_unresolved_log: List[Dict[str, Any]]


def build_plan_inputs(
    *,
    user_profile: UserProfile,
    days: int,
    recipes: List[DataRecipe],
    tag_data: PlanTagData,
    tag_preferences: Any,
    provider: Any,
    pins: List[Any],
    batches: List[Any],
    keep_batch_recipes: bool,
    tag_path: Optional[str] = None,
) -> PlanInputs:
    """Build the recipe pool and planning profile from in-memory inputs. Reads no user files.

    ``tag_preferences`` is any object with the request's tag-filter fields
    (``cuisine``, ``cost_level``, ``prep_time_bucket``, ``dietary_flags``).
    ``keep_batch_recipes`` keeps batch recipes in the pool even when the tag
    filter would drop them. ``tag_path`` is only used in log messages.
    """
    apply_persisted_pins_to_profile(user_profile, pins)
    protected_recipe_ids = (
        [str(b.recipe_id) for b in batches if getattr(b, "recipe_id", None)]
        if keep_batch_recipes
        else None
    )
    filtered, filter_log = _apply_recipe_tag_filter_pre_convert(
        recipes=recipes,
        request_like=tag_preferences,
        tag_path=tag_path,
        protected_recipe_ids=protected_recipe_ids,
        tags_by_id=tag_data.tags_by_id,
    )
    print(
        json.dumps(filter_log, sort_keys=True, ensure_ascii=True),
        file=sys.stderr,
    )

    provider.resolve_all(extract_ingredient_names(filtered))
    calculator = NutritionCalculator(provider)
    nutrition_unresolved_log: List[Dict[str, Any]] = []
    recipe_pool = convert_recipes(
        filtered,
        calculator,
        unresolved_log=nutrition_unresolved_log,
    )
    _attach_canonical_recipe_tags(
        recipe_pool,
        tag_data.canonical_slugs_by_id,
        tag_data.hard_eligible_slugs_by_id,
    )
    planning_profile = convert_profile(user_profile, days)
    planning_profile.batch_locks = planning_batch_locks_from_batches(batches)
    return PlanInputs(
        recipes=filtered,
        recipe_pool=recipe_pool,
        recipe_by_id={r.id: r for r in recipe_pool},
        planning_profile=planning_profile,
        filter_log=filter_log,
        nutrition_unresolved_log=nutrition_unresolved_log,
    )


def format_plan_response(
    result: Any,
    inputs: PlanInputs,
    *,
    user_profile: UserProfile,
    days: int,
    pins: List[Any],
    batches: List[Any],
    recipe_by_id: Optional[Dict[str, PlanningRecipe]] = None,
) -> Dict[str, Any]:
    """Format a planner result as the plan response, with failure explanations and warnings.

    ``recipe_by_id`` overrides the input pool when planning added recipes (LLM-assisted modes).
    """
    recipe_by_id = recipe_by_id if recipe_by_id is not None else inputs.recipe_by_id
    out = format_result_json(
        result,
        recipe_by_id,
        inputs.planning_profile,
        days,
        build_planned_meal_metadata_index(batches, pins),
    )
    attach_failure_explanations(
        out, result, inputs.planning_profile, list(recipe_by_id.values()), days
    )
    _merge_filter_warnings(out, inputs.filter_log)
    _merge_exclusion_warnings(out, user_profile, list(recipe_by_id.values()))
    _merge_nutrition_warnings(out, inputs.nutrition_unresolved_log)
    return out


def _mapped_nutrition_to_resolve_payload(
    *,
    source: Literal["usda", "local"],
    fdc_id: Optional[int],
    name: str,
    description: Optional[str],
    nutrition: MappedNutrition,
) -> Dict[str, Any]:
    micro = nutrition.micronutrients
    micronutrients: Dict[str, float] = {}
    for f in dc_fields(micro):
        val = float(getattr(micro, f.name))
        if val != 0.0:
            micronutrients[f.name] = val
    per_100g: Dict[str, float] = {
        "calories": float(nutrition.calories),
        "protein_g": float(nutrition.protein_g),
        "fat_g": float(nutrition.fat_g),
        "carbs_g": float(nutrition.carbs_g),
    }
    return {
        "source": source,
        "fdc_id": str(fdc_id) if fdc_id is not None else None,
        "name": name,
        "description": description,
        "per_100g": per_100g,
        "micronutrients": micronutrients,
        "nutrition_by_unit": None,
    }


def _flutter_ingredient_entries(
    recipe: DataRecipe,
    calculator: NutritionCalculator,
) -> List[Dict[str, Any]]:
    """Map data-layer recipe lines to Flutter `RecipeIngredientEntry` JSON.

    Each measurable line carries the record's per-100 g nutrition and its
    ``unit_conversions`` (``NutritionCalculator.unit_conversions``). A line whose
    ingredient or unit doesn't resolve is still returned, with zeros and
    ``resolved: false`` -- never silent zeros on a resolved line. Any other error
    propagates to the endpoint's error envelope.
    """
    out: List[Dict[str, Any]] = []
    for idx, ing in enumerate(recipe.ingredients):
        entry: Dict[str, Any] = {
            "ingredient_id": f"{recipe.id}:line:{idx}",
            "ingredient_name": ing.name,
            "quantity": float(ing.quantity),
            "unit": ing.unit,
            "calories_per_100g": 0.0,
            "protein_per_100g": 0.0,
            "carbs_per_100g": 0.0,
            "fat_per_100g": 0.0,
            "micronutrients_per_100g": {},
            "unit_conversions": {},
            "resolved": True,
        }
        out.append(entry)
        if ing.is_to_taste:
            continue
        info = calculator.provider.get_ingredient_info(ing.name)
        if info is None:
            entry["resolved"] = False
            continue
        entry["unit_conversions"] = NutritionCalculator.unit_conversions(info)
        # The line's own unit, as the calculator converts it (oz, aliases,
        # BASE_SERVING_WEIGHTS such as eggs ``large``): grams for quantity 1.
        unit_grams = calculator.record_grams(replace(ing, quantity=1.0), info)
        if unit_grams is not None and unit_grams > 0:
            entry["unit_conversions"].setdefault(ing.unit, float(unit_grams))
        if ing.grams_per_unit is not None and unit_grams is None:
            # The line's own weight (BE-19); the record wins when it has the unit.
            entry["unit_conversions"][ing.unit] = float(ing.grams_per_unit)
        try:
            grams = calculator.to_grams(ing, info)
            prof = calculator.calculate_ingredient_nutrition(ing)
        except IngredientNotFoundError:
            # Unknown unit or no nutrition block: the planner drops this recipe too.
            entry["resolved"] = False
            continue
        if grams <= 0:
            entry["resolved"] = False
            continue
        factor = 100.0 / grams
        micro_per_100g: Dict[str, float] = {}
        if prof.micronutrients is not None:
            for field in NutritionCalculator.MICRONUTRIENT_FIELDS:
                scaled = float(getattr(prof.micronutrients, field, 0.0)) * factor
                if scaled != 0.0:
                    micro_per_100g[field] = scaled
        entry.update(
            {
                "calories_per_100g": float(prof.calories) * factor,
                "protein_per_100g": float(prof.protein_g) * factor,
                "carbs_per_100g": float(prof.carbs_g) * factor,
                "fat_per_100g": float(prof.fat_g) * factor,
                "micronutrients_per_100g": micro_per_100g,
            }
        )
    return out


def _micronutrient_totals_dict(profile: MicronutrientProfile) -> Dict[str, float]:
    d: Dict[str, float] = {}
    for field in NutritionCalculator.MICRONUTRIENT_FIELDS:
        v = float(getattr(profile, field, 0.0))
        if v != 0.0:
            d[field] = v
    return d


def _local_ingredient_to_resolve_payload(data: Dict[str, Any]) -> Dict[str, Any]:
    """Serialize a NutritionDB ingredient dict into a resolve DTO."""
    by_unit: Dict[str, Dict[str, float]] = {}
    primary_per_100g: Optional[Dict[str, float]] = None
    primary_micros: Dict[str, float] = {}
    macro_keys = {"calories", "protein_g", "fat_g", "carbs_g"}

    for k, v in data.items():
        if k.startswith("per_") and isinstance(v, dict):
            block: Dict[str, float] = {}
            for kk, vv in v.items():
                if isinstance(vv, (int, float)):
                    block[kk] = float(vv)
            if block:
                by_unit[k] = block
                if k == "per_100g":
                    primary_per_100g = {
                        kk: vv for kk, vv in block.items() if kk in macro_keys
                    }
                    primary_micros = {
                        kk: vv for kk, vv in block.items() if kk not in macro_keys
                    }

    meta = {
        mk: float(data[mk])
        for mk in ("scoop_size_g", "large_size_g")
        if mk in data and isinstance(data[mk], (int, float))
    }
    return {
        "source": "local",
        "fdc_id": None,
        "name": str(data.get("name", "")),
        "description": None,
        "per_100g": primary_per_100g,
        "micronutrients": primary_micros,
        "nutrition_by_unit": by_unit or None,
        "metadata": meta or None,
    }


def _resolved_ul_kwargs(user_profile: UserProfile) -> Dict[str, Any]:
    """``{"resolved_ul": ...}`` for the profile's demographic, or ``{}`` when unset (BE-17).

    Empty when unset, so planner calls are exactly what they were before ULs were wired.
    """
    resolved_ul = upper_limits_for(getattr(user_profile, "demographic", None))
    return {"resolved_ul": resolved_ul} if resolved_ul is not None else {}


def _build_user_profile(
    request: PlanRequest,
    *,
    persisted_pins: Optional[List[Any]] = None,
) -> tuple[UserProfile, List[str]]:
    daily_fat_g = (request.daily_fat_g_min, request.daily_fat_g_max)
    # Derived carbs + validity (§2.1 / §4.2); raises MacroTargetsError.
    daily_carbs_g = validate_macro_targets(
        request.daily_calories,
        request.daily_protein_g,
        daily_fat_g[0],
        daily_fat_g[1],
    )

    warnings: List[str] = []
    schedule_days: Optional[List[DaySchedule]] = None
    schedule_dict: Dict[str, int]

    if request.schedule_days is not None:
        schedule_days = list(request.schedule_days)
        if request.schedule is not None:
            warnings.append(
                "Both schedule_days and legacy schedule were provided; using schedule_days."
            )
        schedule_dict, sw = schedule_days_to_meal_only_legacy_dict(schedule_days)
        warnings.extend(sw)
    else:
        assert request.schedule is not None
        schedule_days, mw = legacy_schedule_dict_to_schedule_days(
            request.schedule, days=request.days
        )
        warnings.extend(mw)
        schedule_dict = canonical_day_to_meal_only_legacy_dict(schedule_days[0])

    profile = UserProfile(
        daily_calories=request.daily_calories,
        daily_protein_g=request.daily_protein_g,
        daily_fat_g=daily_fat_g,
        daily_carbs_g=daily_carbs_g,
        schedule={str(k): int(v) for k, v in schedule_dict.items()},
        liked_foods=[str(food) for food in request.liked_foods],
        disliked_foods=[str(food) for food in request.disliked_foods],
        allergies=[str(allergen) for allergen in request.allergies],
        dietary_flags=(
            [str(getattr(f, "value", f)) for f in request.dietary_flags]
            if request.dietary_flags is not None
            else None
        ),
        daily_micronutrient_targets=request.micronutrient_goals,
        micronutrient_weekly_min_fraction=request.micronutrient_weekly_min_fraction,
        micronutrient_must_meet=list(request.micronutrient_must_meet) or None,
        max_daily_calories=request.max_daily_calories,
        schedule_days=schedule_days,
        pins=list(persisted_pins or []),
        demographic=request.demographic,
    )
    return profile, warnings


def _profile_pin_to_dict(pin: Any) -> Dict[str, Any]:
    return {
        "day_index": int(pin.day_index),
        "slot_index": int(pin.slot_index),
        "recipe_id": str(pin.recipe_id),
    }


def _validate_recipe_exists(recipe_id: str) -> None:
    recipe = RecipeDB(recipes_path).get_recipe_by_id(recipe_id)
    if recipe is None:
        raise ApiContractError(RECIPE_NOT_FOUND, f"No recipe with id {recipe_id!r}")


def build_llm_client() -> LLMClient:
    """Factory for LLM client creation (patchable in tests)."""
    llm_settings = load_llm_settings()
    return LLMClient(llm_settings)


def build_usda_provider() -> APIIngredientProvider:
    """Factory for USDA-backed ingredient provider creation (patchable in tests)."""
    usda_client = USDAClient.from_env()
    cached_lookup = CachedIngredientLookup(usda_client=usda_client)
    return APIIngredientProvider(cached_lookup)


class RecipeGenerationRequest(BaseModel):
    context: Dict[str, Any]
    count: int = Field(..., ge=1, le=20)


class RecipeGenerationFailure(BaseModel):
    code: str
    message: str


class RecipeGenerationResponse(BaseModel):
    accepted_count: int
    rejected_count: int
    recipe_ids: List[str]
    failures: List[RecipeGenerationFailure]


class IngredientMatchRequest(BaseModel):
    queries: List[constr(strip_whitespace=True, min_length=1)] = Field(
        ..., min_length=1
    )


class IngredientMatchAcceptedItem(BaseModel):
    original_query: str
    normalized_name: str
    confidence: float


class IngredientMatchRejectedItem(BaseModel):
    code: str
    message: str
    original_query: str


class IngredientMatchResponse(BaseModel):
    accepted: List[IngredientMatchAcceptedItem]
    rejected: List[IngredientMatchRejectedItem]


class IngredientSearchResultItem(BaseModel):
    fdc_id: str
    description: str
    score: float


class IngredientSearchResponse(BaseModel):
    results: List[IngredientSearchResultItem]


class IngredientResolveRequest(BaseModel):
    """Resolve by USDA id or by canonical name (+ ingredient source)."""

    fdc_id: Optional[int] = Field(default=None, gt=0)
    name: Optional[str] = None
    ingredient_source: Optional[str] = Field(default=None, pattern="^(local|api)$")

    @model_validator(mode="after")
    def _fdc_or_name(self) -> "IngredientResolveRequest":
        if self.fdc_id is not None:
            return self
        raw = (self.name or "").strip()
        if not raw:
            raise ValueError("Provide fdc_id or a non-empty name")
        if self.ingredient_source is None:
            raise ValueError("ingredient_source is required when resolving by name")
        return self


class NutritionIngredientLine(BaseModel):
    name: constr(strip_whitespace=True, min_length=1)  # type: ignore[valid-type]
    quantity: float = Field(..., ge=0)
    unit: str = Field(..., min_length=1)
    grams_per_unit: Optional[float] = Field(
        None,
        gt=0,
        description=(
            "Weight in grams of one `unit` of this line (e.g. the Ingredient Hub's cup "
            "weight), as on recipe sync lines. Used only when the ingredient record has "
            "no conversion for the unit."
        ),
    )


class NutritionSummaryRequest(BaseModel):
    servings: int = Field(1, ge=1)
    ingredients: List[NutritionIngredientLine] = Field(..., min_length=1)


def _field_path_from_loc(loc: tuple[Any, ...]) -> str:
    return ".".join(str(part) for part in loc if part != "body")


def _profile_schedule_validation_error(
    field_errors: List[Dict[str, str]],
) -> JSONResponse:
    return JSONResponse(
        status_code=400,
        content={
            "error": {
                "code": "PROFILE_SCHEDULE_INVALID",
                "message": "Invalid profile schedule.",
                "details": {"field_errors": field_errors},
            }
        },
    )


def _validate_schedule_days_payload(payload: Any) -> tuple[List[DaySchedule], List[Dict[str, str]]]:
    field_errors: List[Dict[str, str]] = []
    if not isinstance(payload, dict):
        field_errors.append(
            {
                "code": "INVALID_FIELD",
                "field_path": "",
                "message": "Request body must be a JSON object.",
            }
        )
        return [], field_errors

    allowed_keys = {"schedule_days"}
    for key in sorted(payload.keys()):
        if key not in allowed_keys:
            field_errors.append(
                {
                    "code": "INVALID_FIELD",
                    "field_path": str(key),
                    "message": "Extra inputs are not permitted",
                }
            )
    if "schedule_days" not in payload:
        field_errors.append(
            {
                "code": "INVALID_FIELD",
                "field_path": "schedule_days",
                "message": "Field required",
            }
        )
        return [], field_errors

    raw_schedule_days = payload.get("schedule_days")
    if not isinstance(raw_schedule_days, list):
        field_errors.append(
            {
                "code": "INVALID_FIELD",
                "field_path": "schedule_days",
                "message": "Input should be a valid list",
            }
        )
        return [], field_errors
    if not raw_schedule_days:
        field_errors.append(
            {
                "code": "INVALID_FIELD",
                "field_path": "schedule_days",
                "message": "schedule_days must contain at least one day.",
            }
        )
        return [], field_errors

    parsed_days: List[DaySchedule] = []
    for i, day_payload in enumerate(raw_schedule_days):
        try:
            day = DaySchedule.model_validate(day_payload)
        except ValidationError as exc:
            for err in exc.errors():
                field_path = _field_path_from_loc(("schedule_days", i, *err.get("loc", ())))
                field_errors.append(
                    {
                        "code": "INVALID_FIELD",
                        "field_path": field_path,
                        "message": str(err.get("msg", "Invalid value")),
                    }
                )
            continue
        except ValueError as exc:
            field_errors.append(
                {
                    "code": "INVALID_FIELD",
                    "field_path": f"schedule_days.{i}",
                    "message": str(exc),
                }
            )
            continue
        parsed_days.append(day)

    for idx, day in enumerate(sorted(parsed_days, key=lambda d: d.day_index)):
        expected = idx + 1
        if day.day_index != expected:
            field_errors.append(
                {
                    "code": "INVALID_FIELD",
                    "field_path": f"schedule_days.{idx}.day_index",
                    "message": f"day_index must be {expected}, got {day.day_index}",
                }
            )

    return parsed_days, sorted(
        field_errors, key=lambda item: (item["field_path"], item["message"])
    )


def _nutrition_line_to_data_ingredient(line: NutritionIngredientLine) -> DataIngredient:
    unit = line.unit.strip()
    lowered = unit.lower()
    is_tt = lowered == "to taste" or "to taste" in lowered
    qty = 0.0 if is_tt else float(line.quantity)
    return DataIngredient(
        name=line.name.strip(),
        quantity=qty,
        unit=unit,
        is_to_taste=is_tt,
        normalized_unit=unit,
        normalized_quantity=qty,
        # Line weight (BE-19): the calculator uses it only when the record has no
        # conversion for the unit.
        grams_per_unit=None if is_tt else line.grams_per_unit,
    )


@app.get("/api/v1/llm/status")
@app.get("/api/llm/status")
def llm_status_endpoint() -> Dict[str, Any]:
    """Whether LLM is enabled in this API process's environment (no secrets exposed)."""

    settings = load_llm_settings()
    return {"enabled": bool(settings.enabled)}


@app.post(
    "/api/v1/plan",
    response_model=PlanResponse,
    response_model_exclude_none=True,
    responses={400: {"model": ApiErrorResponse}},
)
@app.post(
    "/api/plan",
    response_model=PlanResponse,
    response_model_exclude_none=True,
    responses={400: {"model": ApiErrorResponse}},
)
async def plan_meals_endpoint(
    request: Request,
    plan_request: PlanRequest,
) -> Dict[str, Any]:
    try:
        raw_payload = await request.json()
        if isinstance(raw_payload, dict) and "active_batches" in raw_payload:
            logger.warning(
                "Ignoring client-supplied active_batches in /api/v1/plan payload."
            )

        parity_ctx = hydrate_parity_plan_context(seed=None)
        try:
            user_profile, sched_warnings = _build_user_profile(
                plan_request,
                persisted_pins=parity_ctx.persisted_pins,
            )
        except MacroTargetsError as exc:
            return JSONResponse(
                status_code=400,
                content={
                    "error": {
                        "code": "INVALID_REQUEST",
                        "message": exc.message,
                        "details": {"reason": exc.reason, **exc.details},
                    }
                },
            )
        recipe_db = RecipeDB(recipes_path)
        all_recipes = recipe_db.get_all_recipes()
        all_recipes = _filter_recipes_by_ids(all_recipes, plan_request.recipe_ids)
        active_batches = parity_ctx.active_batches

        tag_path = getattr(plan_request, "recipe_tags_path", None) or DEFAULT_TAG_PATH
        if plan_request.ingredient_source == "api":
            usda_client = USDAClient.from_env()
            cached_lookup = CachedIngredientLookup(usda_client=usda_client)
            provider = APIIngredientProvider(cached_lookup)
        else:
            nutrition_db = NutritionDB(ingredients_path)
            provider = LocalIngredientProvider(nutrition_db)

        inputs = build_plan_inputs(
            user_profile=user_profile,
            days=plan_request.days,
            recipes=all_recipes,
            tag_data=load_plan_tag_data(tag_path),
            tag_preferences=plan_request,
            provider=provider,
            pins=parity_ctx.persisted_pins,
            batches=active_batches,
            keep_batch_recipes=True,
            tag_path=tag_path,
        )
        recipe_pool = inputs.recipe_pool
        recipe_by_id = inputs.recipe_by_id
        planning_profile = inputs.planning_profile
        effective_plan_request = build_plan_request_from_profile(
            user_profile,
            inputs.recipes,
            active_batches,
            parity_ctx.seed,
            days=plan_request.days,
        )
        logger.debug(
            "Built effective plan request for /api/v1/plan with keys=%s seed=%s",
            sorted(effective_plan_request.keys()),
            parity_ctx.seed,
        )

        llm_settings = load_llm_settings()
        planning_mode_provided = plan_request.planning_mode is not None
        effective_mode = plan_request.planning_mode
        if effective_mode is None:
            # Omitted => deterministic regardless of LLM env (assisted modes are explicit-only).
            effective_mode = "deterministic"

        ul_kwargs = _resolved_ul_kwargs(user_profile)
        if effective_mode == "deterministic":
            result = plan_meals(planning_profile, recipe_pool, plan_request.days, **ul_kwargs)
        else:
            if not llm_settings.enabled:
                raise LLMPlanningModeError(
                    error_code="LLM_DISABLED",
                    message=(
                        f"planning_mode={effective_mode!r} requires LLM_ENABLED/LLM_API_KEY."
                    ),
                )

            # Feedback-enabled planning routes through an outer orchestrator.
            llm_client = build_llm_client()
            validation_provider = build_usda_provider()

            # Mode controls cache behavior and strictness on cache miss.
            deterministic_strict_override = None
            use_feedback_cache = True
            force_live_generation = False

            if effective_mode == "assisted":
                deterministic_strict_override = (
                    False if planning_mode_provided else None
                )
                use_feedback_cache = True
                force_live_generation = False
            elif effective_mode == "assisted_cached":
                deterministic_strict_override = True
                use_feedback_cache = True
                force_live_generation = False
            elif effective_mode == "assisted_live":
                deterministic_strict_override = False
                use_feedback_cache = False
                force_live_generation = True

            result = plan_with_llm_feedback(
                planning_profile,
                recipe_pool,
                plan_request.days,
                max_feedback_retries=3,
                recipes_path=recipes_path,
                client=llm_client,
                provider=validation_provider,
                deterministic_strict_override=deterministic_strict_override,
                use_feedback_cache=use_feedback_cache,
                force_live_generation=force_live_generation,
                **ul_kwargs,
            )

            # Ensure formatter sees any recipes persisted by the feedback loop.
            recipe_db_updated = RecipeDB(recipes_path)
            all_recipes_updated = recipe_db_updated.get_all_recipes()
            ingredient_names_updated = extract_ingredient_names(all_recipes_updated)
            validation_provider.resolve_all(ingredient_names_updated)
            calculator_updated = NutritionCalculator(validation_provider)
            canonical_tag_slugs_by_id = load_canonical_recipe_tag_slugs(tag_path)
            hard_eligible_tag_slugs_by_id = load_hard_eligible_recipe_tag_slugs(tag_path)
            recipe_pool_updated = convert_recipes(all_recipes_updated, calculator_updated)
            _attach_canonical_recipe_tags(
                recipe_pool_updated,
                canonical_tag_slugs_by_id,
                hard_eligible_tag_slugs_by_id,
            )
            recipe_by_id = {r.id: r for r in recipe_pool_updated}

        out = format_plan_response(
            result,
            inputs,
            user_profile=user_profile,
            days=plan_request.days,
            pins=parity_ctx.persisted_pins,
            batches=active_batches,
            recipe_by_id=recipe_by_id,
        )
        merge_schedule_warnings_into_result(
            out,
            sched_warnings,
            deprecated_legacy=plan_request.schedule_days is None and plan_request.schedule is not None,
        )
        return out
    except HTTPException:
        raise
    except Exception as exc:
        status_code, payload = map_exception_to_api_error(exc)
        # Per contract: structured error payload (never raw exception details).
        return JSONResponse(status_code=status_code, content=payload)


@app.post("/api/v1/plan-from-text", response_model=PlanResponse, response_model_exclude_none=True)
@app.post("/api/plan-from-text", response_model=PlanResponse, response_model_exclude_none=True)
def plan_from_text_endpoint(request: PlanFromTextRequest) -> Dict[str, Any]:
    try:
        llm_settings = load_llm_settings()
        planning_mode_provided = request.planning_mode is not None
        effective_mode = request.planning_mode
        if effective_mode is None:
            # Omitted => deterministic regardless of LLM env (assisted modes are explicit-only).
            effective_mode = "deterministic"

        if effective_mode == "deterministic":
            # Deterministic mode MUST not invoke any LLM logic.
            # Prompt must be explicit PlannerConfigJson-compatible JSON.
            try:
                parsed_prompt = json.loads(request.prompt)
            except json.JSONDecodeError as e:
                raise PlannerConfigParsingError(
                    error_code="INVALID_NL_INPUT",
                    message="deterministic mode requires prompt to be PlannerConfigJson-compatible JSON",
                    details={"json_error": str(e)},
                ) from e

            try:
                cfg = PlannerConfigJson.model_validate(parsed_prompt)
            except Exception as e:
                raise PlannerConfigParsingError(
                    error_code="LLM_SCHEMA_VALIDATION_ERROR",
                    message="deterministic prompt JSON did not match PlannerConfigJson schema",
                    details={"error": str(e)},
                ) from e

            user_profile = user_profile_from_planner_config(cfg)
            user_profile.demographic = request.demographic
            days = int(cfg.days)
            # Deterministic mode only allows explicit request fields for recipe-pool filtering;
            # never infer cuisine/cost from the prompt.
            parsed_cost_level = None
            parsed_cuisines = None
            parsed_dietary_flags = None
            nl_interpretation = planner_config_interpretation_report(cfg)
        else:
            if not llm_settings.enabled:
                raise LLMPlanningModeError(
                    error_code="LLM_DISABLED",
                    message=(
                        f"planning_mode={effective_mode!r} requires LLM_ENABLED/LLM_API_KEY."
                    ),
                )

            client = build_llm_client()
            cfg = parse_nl_config(client, request.prompt)
            user_profile = user_profile_from_planner_config(cfg)
            user_profile.demographic = request.demographic
            days = int(cfg.days)

            # LLM overhaul Stage 8: cuisine/budget inferred from the prompt are soft preferences
            # (liked_foods / fat-range default) and are NEVER turned into hard pool filters.
            # Explicit diet statements (vegan, gluten-free, ...) are hard and travel through the
            # typed constraints block into the canonical dietary_flags tag filter.
            parsed_cost_level = None
            parsed_cuisines = None
            parsed_dietary_flags = (
                list(cfg.constraints.dietary_flags) if cfg.constraints and cfg.constraints.dietary_flags else None
            )
            nl_interpretation = planner_config_interpretation_report(cfg)

        recipe_db = RecipeDB(recipes_path)
        all_recipes = recipe_db.get_all_recipes()

        # Build tag filter preferences:
        # - assisted modes use baseline cuisine + cost_level from prompt cfg
        # - deterministic modes set parsed_cost_level/parsed_cuisines=None, so
        #   only explicit request fields are used for filtering.
        final_cuisines = (
            request.cuisine if request.cuisine is not None else parsed_cuisines
        )
        final_cost_level = (
            request.cost_level if request.cost_level is not None else parsed_cost_level
        )
        final_dietary_flags = (
            request.dietary_flags if request.dietary_flags is not None else parsed_dietary_flags
        )

        tag_path = getattr(request, "recipe_tags_path", None) or DEFAULT_TAG_PATH
        shim = type(
            "_TagPrefShim",
            (),
            {
                "cuisine": final_cuisines,
                "cost_level": final_cost_level,
                "prep_time_bucket": request.prep_time_bucket,
                "dietary_flags": final_dietary_flags,
            },
        )()
        if request.ingredient_source == "api":
            provider = build_usda_provider()
        else:
            nutrition_db = NutritionDB(ingredients_path)
            provider = LocalIngredientProvider(nutrition_db)

        parity_ctx = hydrate_parity_plan_context(seed=None)
        active_batches = parity_ctx.active_batches
        inputs = build_plan_inputs(
            user_profile=user_profile,
            days=days,
            recipes=all_recipes,
            tag_data=load_plan_tag_data(tag_path),
            tag_preferences=shim,
            provider=provider,
            pins=parity_ctx.persisted_pins,
            batches=active_batches,
            keep_batch_recipes=False,
            tag_path=tag_path,
        )
        recipe_pool = inputs.recipe_pool
        recipe_by_id = inputs.recipe_by_id
        planning_profile = inputs.planning_profile

        ul_kwargs = _resolved_ul_kwargs(user_profile)
        if effective_mode == "deterministic":
            result = plan_meals(planning_profile, recipe_pool, days, **ul_kwargs)
        else:
            llm_client = build_llm_client()
            validation_provider = build_usda_provider()

            # Mode controls cache behavior and strictness on cache miss.
            deterministic_strict_override = None
            use_feedback_cache = True
            force_live_generation = False

            if effective_mode == "assisted":
                deterministic_strict_override = (
                    False if planning_mode_provided else None
                )
                use_feedback_cache = True
                force_live_generation = False
            elif effective_mode == "assisted_cached":
                deterministic_strict_override = True
                use_feedback_cache = True
                force_live_generation = False
            elif effective_mode == "assisted_live":
                deterministic_strict_override = False
                use_feedback_cache = False
                force_live_generation = True

            result = plan_with_llm_feedback(
                planning_profile,
                recipe_pool,
                days,
                max_feedback_retries=3,
                recipes_path=recipes_path,
                client=llm_client,
                provider=validation_provider,
                deterministic_strict_override=deterministic_strict_override,
                use_feedback_cache=use_feedback_cache,
                force_live_generation=force_live_generation,
                **ul_kwargs,
            )

            # Ensure formatter sees any recipes persisted by the feedback loop.
            recipe_db_updated = RecipeDB(recipes_path)
            all_recipes_updated = recipe_db_updated.get_all_recipes()
            ingredient_names_updated = extract_ingredient_names(all_recipes_updated)
            validation_provider.resolve_all(ingredient_names_updated)
            calculator_updated = NutritionCalculator(validation_provider)
            canonical_tag_slugs_by_id = load_canonical_recipe_tag_slugs(tag_path)
            hard_eligible_tag_slugs_by_id = load_hard_eligible_recipe_tag_slugs(tag_path)
            recipe_pool_updated = convert_recipes(all_recipes_updated, calculator_updated)
            _attach_canonical_recipe_tags(
                recipe_pool_updated,
                canonical_tag_slugs_by_id,
                hard_eligible_tag_slugs_by_id,
            )
            recipe_by_id = {r.id: r for r in recipe_pool_updated}

        out = format_plan_response(
            result,
            inputs,
            user_profile=user_profile,
            days=days,
            pins=parity_ctx.persisted_pins,
            batches=active_batches,
            recipe_by_id=recipe_by_id,
        )
        warnings_out = out.get("warnings") if isinstance(out.get("warnings"), dict) else {}
        warnings_out["nl_interpretation"] = nl_interpretation
        out["warnings"] = warnings_out
        return out
    except HTTPException:
        raise
    except Exception as exc:
        status_code, payload = map_exception_to_api_error(exc)
        return JSONResponse(status_code=status_code, content=payload)


class RecipeTagGenerationRequest(BaseModel):
    recipes_path: Optional[str] = None
    recipe_tags_path: Optional[str] = None
    # Explicit opt-in required to avoid implicit LLM usage for tagging.
    llm_enabled: bool = False


class RecipeTagGenerationResponse(BaseModel):
    tagged_recipe_count: int


@app.post("/api/v1/recipes/tags/generate", response_model=RecipeTagGenerationResponse)
@app.post("/api/recipes/tags/generate", response_model=RecipeTagGenerationResponse)
def generate_recipe_tags_endpoint(
    request: RecipeTagGenerationRequest,
) -> RecipeTagGenerationResponse:
    try:
        if not request.llm_enabled:
            raise HTTPException(
                status_code=400,
                detail="LLM usage disabled for tagging operation",
            )

        client = build_llm_client()

        recipes_file = getattr(request, "recipes_path", None) or recipes_path
        recipe_db = RecipeDB(recipes_file)
        all_recipes = recipe_db.get_all_recipes()

        tags_by_id = tag_recipes(client, all_recipes)

        tag_path = getattr(request, "recipe_tags_path", None) or DEFAULT_TAG_PATH
        upsert_recipe_tags(tag_path, tags_by_id)

        return RecipeTagGenerationResponse(tagged_recipe_count=len(tags_by_id))
    except HTTPException:
        raise
    except Exception as exc:
        status_code, payload = map_exception_to_api_error(exc)
        return JSONResponse(status_code=status_code, content=payload)


@app.post("/api/v1/recipes/generate-validated", response_model=RecipeGenerationResponse)
@app.post("/api/recipes/generate-validated", response_model=RecipeGenerationResponse)
def generate_validated_recipes_endpoint(
    request: RecipeGenerationRequest,
) -> RecipeGenerationResponse:
    try:
        client = build_llm_client()
        provider = build_usda_provider()

        summary = generate_validate_persist_recipes(
            context=request.context,
            count=request.count,
            recipes_path=recipes_path,
            provider=provider,
            client=client,
        )

        rejected = summary.get("rejected", [])
        failures: List[RecipeGenerationFailure] = []
        for item in rejected:
            failures.append(
                RecipeGenerationFailure(
                    code=str(item.get("error_code", "VALIDATION_FAILURE")),
                    message=str(item.get("message", "")),
                )
            )

        recipe_ids = summary.get("persisted_ids", [])
        return RecipeGenerationResponse(
            accepted_count=len(recipe_ids),
            rejected_count=len(rejected),
            recipe_ids=list(recipe_ids),
            failures=failures,
        )
    except HTTPException:
        raise
    except Exception as exc:
        status_code, payload = map_exception_to_api_error(exc)
        return JSONResponse(status_code=status_code, content=payload)


def _extract_original_query_from_field_errors(
    field_errors: List[str],
) -> str:
    for item in field_errors:
        if item.startswith("original_query="):
            return item.split("=", 1)[1]
    return ""


@app.post("/api/v1/ingredients/match", response_model=IngredientMatchResponse)
@app.post("/api/ingredients/match", response_model=IngredientMatchResponse)
def ingredient_match_endpoint(request: IngredientMatchRequest) -> IngredientMatchResponse:
    try:
        client = build_llm_client()
        provider = build_usda_provider()

        matches = match_ingredient_queries(client, request.queries)
        accepted, failures = validate_matches(matches, provider)

        accepted_items: List[IngredientMatchAcceptedItem] = []
        for m in accepted:
            accepted_items.append(
                IngredientMatchAcceptedItem(
                    original_query=m.query,
                    normalized_name=m.normalized_name,
                    confidence=m.confidence,
                )
            )

        rejected_items: List[IngredientMatchRejectedItem] = []
        for f in failures:
            rejected_items.append(
                IngredientMatchRejectedItem(
                    code=f.error_code,
                    message=f.message,
                    original_query=_extract_original_query_from_field_errors(
                        f.field_errors
                    ),
                )
            )

        return IngredientMatchResponse(
            accepted=accepted_items,
            rejected=rejected_items,
        )
    except HTTPException:
        raise
    except Exception as exc:
        status_code, payload = map_exception_to_api_error(exc)
        return JSONResponse(status_code=status_code, content=payload)


@app.get("/api/v1/ingredients/search", response_model=IngredientSearchResponse)
def ingredient_search_endpoint(
    q: str = Query(..., min_length=1, description="USDA FoodData Central search query"),
    page: int = Query(1, ge=1, description="1-based page number (USDA pageNumber)"),
    page_size: int = Query(25, ge=1, le=50),
    data_types: Literal["all", "sr_legacy_only"] = Query(
        "all",
        description=(
            "FDC dataType filter: 'all' searches SR Legacy, Foundation, Survey, and "
            "Branded; 'sr_legacy_only' restricts to SR Legacy (typical whole ingredients)."
        ),
    ),
) -> Any:
    """Deterministic USDA search suggestions (no LLM)."""
    try:
        client = USDAClient.from_env()
        foods = client.search_candidates(
            q,
            page_size=page_size,
            page_number=page,
            include_branded=True,
            data_types=data_types,
        )
        results: List[IngredientSearchResultItem] = []
        base_rank = (page - 1) * page_size
        for i, food in enumerate(foods):
            fdc = food.get("fdcId")
            desc = str(food.get("description") or "")
            if fdc is None:
                continue
            dt = DataType.from_string(str(food.get("dataType", "")))
            type_rank = DataType.priority(dt) if dt is not None else 999
            score = float(type_rank * 1000 + base_rank + i)
            results.append(
                IngredientSearchResultItem(
                    fdc_id=str(int(fdc)),
                    description=desc,
                    score=score,
                )
            )
        return IngredientSearchResponse(results=results)
    except HTTPException:
        raise
    except USDALookupError as exc:
        status = 400 if exc.error_code == "INVALID_QUERY" else 502
        return JSONResponse(
            status_code=status,
            content={"error": {"code": exc.error_code, "message": exc.message}},
        )
    except Exception as exc:
        status_code, payload = map_exception_to_api_error(exc)
        return JSONResponse(status_code=status_code, content=payload)


@app.post("/api/v1/ingredients/resolve")
def ingredient_resolve_endpoint(request: IngredientResolveRequest) -> Any:
    """Resolve a USDA FDC id or a canonical ingredient name to nutrition facts."""
    try:
        if request.fdc_id is not None:
            usda = USDAClient.from_env()
            details = usda.get_food_details(int(request.fdc_id))
            if not details.success:
                return JSONResponse(
                    status_code=404,
                    content={
                        "error": {
                            "code": details.error_code or "NOT_FOUND",
                            "message": details.error_message or "FDC lookup failed",
                        }
                    },
                )
            mapper = NutrientMapper()
            nutrition = mapper.map_nutrients(details.raw_payload)
            raw_desc = details.raw_payload.get("description")
            desc = str(raw_desc) if raw_desc else None
            name = desc or f"fdc_{request.fdc_id}"
            return _mapped_nutrition_to_resolve_payload(
                source="usda",
                fdc_id=int(request.fdc_id),
                name=name,
                description=desc,
                nutrition=nutrition,
            )

        raw_name = (request.name or "").strip()
        assert request.ingredient_source is not None

        if request.ingredient_source == "local":
            nutrition_db = NutritionDB(ingredients_path)
            info = nutrition_db.get_ingredient_info(raw_name)
            if info is None:
                return JSONResponse(
                    status_code=404,
                    content={
                        "error": {
                            "code": "NOT_FOUND",
                            "message": f"No local ingredient match for {raw_name!r}",
                        }
                    },
                )
            return _local_ingredient_to_resolve_payload(info)

        usda = USDAClient.from_env()
        lookup = CachedIngredientLookup(usda_client=usda)
        entry = lookup.lookup(raw_name.lower())
        if entry is None:
            return JSONResponse(
                status_code=404,
                content={
                    "error": {
                        "code": "NOT_FOUND",
                        "message": f"No USDA-backed match for {raw_name!r}",
                    }
                },
            )
        return _mapped_nutrition_to_resolve_payload(
            source="usda",
            fdc_id=entry.fdc_id,
            name=entry.canonical_name,
            description=entry.description or None,
            nutrition=entry.nutrition,
        )
    except HTTPException:
        raise
    except Exception as exc:
        status_code, payload = map_exception_to_api_error(exc)
        return JSONResponse(status_code=status_code, content=payload)


def _save_time_calculator() -> NutritionCalculator:
    """Calculator for save-time checks: the local provider the plan endpoint builds.

    Local only, never USDA: a recipe whose ingredient exists only via
    ``ingredient_source=api`` is rejected at save (``INGREDIENT_UNRESOLVED``).
    """
    return NutritionCalculator(LocalIngredientProvider(NutritionDB(ingredients_path)))


@app.post("/api/v1/recipes/sync", response_model=RecipeSyncResponse, responses=RECIPE_SAVE_ERROR_RESPONSES)
@app.post("/api/recipes/sync", response_model=RecipeSyncResponse, responses=RECIPE_SAVE_ERROR_RESPONSES)
def sync_recipes_endpoint(body: RecipeSyncRequest) -> Any:
    """Upsert client-owned recipes into the server's file-backed pool by id."""
    try:
        if not body.recipes:
            return RecipeSyncResponse(synced_ids=[])
        errors: List[str] = []
        synced_ids = atomic_upsert_recipes_by_id(
            path=recipes_path,
            items=body.recipes,
            tag_path=DEFAULT_TAG_PATH,
            calculator=_save_time_calculator(),
            errors=errors,
        )
        return RecipeSyncResponse(synced_ids=synced_ids, errors=errors)
    except HTTPException:
        raise
    except Exception as exc:
        status_code, payload = map_exception_to_api_error(exc)
        return JSONResponse(status_code=status_code, content=payload)


@app.post("/api/v1/recipes", response_model=RecipeSyncResponse, responses=RECIPE_SAVE_ERROR_RESPONSES)
@app.post("/api/recipes", response_model=RecipeSyncResponse, responses=RECIPE_SAVE_ERROR_RESPONSES)
def create_recipe_endpoint(item: RecipeSyncItem) -> Any:
    """Upsert a single recipe (same semantics as sync)."""
    try:
        synced_ids = atomic_upsert_recipes_by_id(
            path=recipes_path,
            items=[item],
            tag_path=DEFAULT_TAG_PATH,
            calculator=_save_time_calculator(),
        )
        return RecipeSyncResponse(synced_ids=synced_ids)
    except HTTPException:
        raise
    except Exception as exc:
        status_code, payload = map_exception_to_api_error(exc)
        return JSONResponse(status_code=status_code, content=payload)


@app.put("/api/v1/recipes/{recipe_id}", response_model=RecipeSyncResponse, responses=RECIPE_SAVE_ERROR_RESPONSES)
@app.put("/api/recipes/{recipe_id}", response_model=RecipeSyncResponse, responses=RECIPE_SAVE_ERROR_RESPONSES)
def put_recipe_endpoint(recipe_id: str, item: RecipeSyncItem) -> Any:
    """Upsert by path id; body [id] must match the path."""
    try:
        if item.id != recipe_id:
            return JSONResponse(
                status_code=400,
                content={
                    "error": {
                        "code": "ID_MISMATCH",
                        "message": "Recipe id in body must match path recipe_id.",
                    }
                },
            )
        synced_ids = atomic_upsert_recipes_by_id(
            path=recipes_path,
            items=[item],
            tag_path=DEFAULT_TAG_PATH,
            calculator=_save_time_calculator(),
        )
        return RecipeSyncResponse(synced_ids=synced_ids)
    except HTTPException:
        raise
    except Exception as exc:
        status_code, payload = map_exception_to_api_error(exc)
        return JSONResponse(status_code=status_code, content=payload)


@app.get("/api/v1/starter_recipes", response_model=StarterRecipesResponse)
def list_starter_recipes() -> Any:
    """The optional starter pack (the bundled sample recipes) a new user can import from."""
    try:
        recipes = RecipeDB(
            user_data.STARTER_RECIPES_PATH, tag_repo_path=user_data.SHIPPED_RECIPE_TAGS_PATH
        ).get_all_recipes()
        shipped_tags = load_recipe_tags(user_data.SHIPPED_RECIPE_TAGS_PATH)
        calculator = NutritionCalculator(LocalIngredientProvider(NutritionDB(ingredients_path)))
        out: List[StarterRecipe] = []
        for recipe in recipes:
            unresolved = calculator.unresolved_ingredient_names(recipe)
            nutrition = None if unresolved else calculator.calculate_recipe_nutrition(recipe)
            tags = shipped_tags.get(recipe.id)
            out.append(
                StarterRecipe(
                    id=recipe.id,
                    name=recipe.name,
                    cooking_time_minutes=int(recipe.cooking_time_minutes),
                    calories_per_serving=round(nutrition.calories, 1) if nutrition else None,
                    protein_g_per_serving=round(nutrition.protein_g, 1) if nutrition else None,
                    tag_slugs_by_type=dict((tags.tag_slugs_by_type or {}) if tags else {}),
                    ready_for_planning=not unresolved,
                    unresolved=list(unresolved),
                )
            )
        return StarterRecipesResponse(recipes=out)
    except Exception as exc:
        status_code, payload = map_exception_to_api_error(exc)
        return JSONResponse(status_code=status_code, content=payload)


@app.get(
    "/api/v1/micronutrient_defaults",
    response_model=MicronutrientDefaultsResponse,
    responses={
        400: {
            "model": ApiErrorResponse,
            "description": "INVALID_REQUEST: demographic missing or not one of the supported values.",
        }
    },
)
def get_micronutrient_defaults(
    demographic: Demographic = Query(
        ..., description="Demographic whose default micronutrient goals to return."
    ),
) -> Any:
    """The new-user default micronutrient goals for a demographic (read-only, BE-20).

    The same default the MCP server applies when ``targets.demographic`` is set. Planning
    over HTTP is unchanged: ``/api/v1/plan`` applies goals only when the request sends them.
    """
    try:
        return MicronutrientDefaultsResponse(
            demographic=demographic,
            micronutrient_goals=default_micronutrient_goals(demographic),
            left_out=list(default_micronutrient_left_out(demographic)),
            upper_limits={k: v for k, v in asdict(upper_limits(demographic)).items() if v is not None},
            micronutrient_weekly_min_fraction=DEFAULT_MICRONUTRIENT_WEEKLY_MIN_FRACTION,
        )
    except Exception as exc:
        status_code, payload = map_exception_to_api_error(exc)
        return JSONResponse(status_code=status_code, content=payload)


@app.post("/api/v1/starter_recipes/import", response_model=StarterImportResponse)
def import_starter_recipes(body: StarterImportRequest) -> Any:
    """Copy chosen starter recipes, and their shipped tags, into the user's pool.

    Idempotent: an id already in the pool is ``skipped: already_in_pool``; an id that
    isn't in the starter pack is ``skipped: not_a_starter_recipe`` (never a 4xx for the
    whole request). An import is an upsert from a fixed source, so it reuses the sync
    and tag-store writers.
    """
    try:
        starters = {row["id"]: row for row in user_data.load_starter_recipes()}
        existing: set[str] = set()
        if Path(recipes_path).exists():
            existing = {r.id for r in RecipeDB(recipes_path).get_all_recipes()}

        imported: List[str] = []
        skipped: List[StarterImportSkipped] = []
        for rid in dict.fromkeys(body.recipe_ids):
            if rid not in starters:
                skipped.append(StarterImportSkipped(id=rid, reason="not_a_starter_recipe"))
            elif rid in existing:
                skipped.append(StarterImportSkipped(id=rid, reason="already_in_pool"))
            else:
                imported.append(rid)

        if imported:
            shipped_tags = load_recipe_tags(user_data.SHIPPED_RECIPE_TAGS_PATH)
            tags = {rid: shipped_tags[rid] for rid in imported if rid in shipped_tags}
            if tags:
                upsert_recipe_tags(DEFAULT_TAG_PATH, tags)
            items = [
                RecipeSyncItem.model_validate(
                    {
                        key: starters[rid][key]
                        for key in (
                            "id",
                            "name",
                            "ingredients",
                            "cooking_time_minutes",
                            "instructions",
                            "default_servings",
                        )
                        if key in starters[rid]
                    }
                )
                for rid in imported
            ]
            atomic_upsert_recipes_by_id(path=recipes_path, items=items, tag_path=None)
        return StarterImportResponse(imported=imported, skipped=skipped)
    except HTTPException:
        raise
    except Exception as exc:
        status_code, payload = map_exception_to_api_error(exc)
        return JSONResponse(status_code=status_code, content=payload)


@app.get("/api/v1/recipes")
@app.get("/api/recipes")
def list_recipes() -> List[Dict[str, str]]:
    try:
        recipe_db = RecipeDB(recipes_path)
        return [{"id": r.id, "name": r.name} for r in recipe_db.get_all_recipes()]
    except Exception as exc:
        status_code, payload = map_exception_to_api_error(exc)
        return JSONResponse(status_code=status_code, content=payload)


@app.get("/api/v1/recipes/{recipe_id}", response_model=RecipeDetailResponse)
def get_recipe_detail(recipe_id: str) -> Any:
    """Full recipe with ingredient lines enriched for the Flutter client."""
    try:
        recipe_db = RecipeDB(recipes_path)
        recipe = recipe_db.get_recipe_by_id(recipe_id)
        if recipe is None:
            return JSONResponse(
                status_code=404,
                content={
                    "error": {
                        "code": "NOT_FOUND",
                        "message": f"No recipe with id {recipe_id!r}",
                    }
                },
            )
        nutrition_db = NutritionDB(ingredients_path)
        calculator = NutritionCalculator(LocalIngredientProvider(nutrition_db))
        ingredients_json = _flutter_ingredient_entries(recipe, calculator)
        canonical_tags = load_recipe_tags(DEFAULT_TAG_PATH)
        recipe_tags = canonical_tags.get(recipe_id)
        tag_slugs_by_type = dict((recipe_tags.tag_slugs_by_type or {}) if recipe_tags else {})
        hard_eligible_by_id = load_hard_eligible_recipe_tag_slugs(DEFAULT_TAG_PATH)
        context_slugs = set(tag_slugs_by_type.get("context", []))
        hard_eligible = hard_eligible_by_id.get(recipe_id, set())
        is_meal_prep_capable = (
            int(recipe.default_servings) >= 2
            and "meal-prep" in context_slugs
            and "meal-prep" in hard_eligible
        )
        return {
            "id": recipe.id,
            "name": recipe.name,
            "servings": int(recipe.default_servings),
            "default_servings": int(recipe.default_servings),
            "cooking_time_minutes": recipe.cooking_time_minutes,
            "instructions": recipe.instructions,
            "ingredients": ingredients_json,
            "tag_slugs_by_type": tag_slugs_by_type,
            "is_meal_prep_capable": is_meal_prep_capable,
            "cuisine": recipe_tags.cuisine if recipe_tags else None,
            "cost_level": recipe_tags.cost_level.value if recipe_tags else None,
            "dietary_flags": (
                [flag.value for flag in recipe_tags.dietary_flags] if recipe_tags else None
            ),
        }
    except HTTPException:
        raise
    except Exception as exc:
        status_code, payload = map_exception_to_api_error(exc)
        return JSONResponse(status_code=status_code, content=payload)


@app.delete("/api/v1/recipes/{recipe_id}")
@app.delete("/api/recipes/{recipe_id}")
def delete_recipe_endpoint(recipe_id: str) -> Any:
    try:
        recipe_db = RecipeDB(recipes_path)
        recipe = recipe_db.get_recipe_by_id(recipe_id)
        if recipe is None:
            return JSONResponse(
                status_code=404,
                content={
                    "error": {
                        "code": "RECIPE_NOT_FOUND",
                        "message": f"No recipe with id {recipe_id!r}",
                    }
                },
            )

        recipe_db._recipes = [r for r in recipe_db._recipes if r.id != recipe_id]  # noqa: SLF001
        recipe_db.save()

        orphaned_count = MealPrepBatchRepository().mark_orphaned_for_recipe(recipe_id)
        return {
            "deleted_id": recipe_id,
            "orphaned_batches": orphaned_count,
        }
    except HTTPException:
        raise
    except Exception as exc:
        status_code, payload = map_exception_to_api_error(exc)
        return JSONResponse(status_code=status_code, content=payload)


@app.post("/api/v1/nutrition/summary")
def nutrition_summary_endpoint(request: NutritionSummaryRequest) -> Any:
    """Server-authoritative macro and micro totals for a draft ingredient list."""
    try:
        nutrition_db = NutritionDB(ingredients_path)
        try:
            usda_client = USDAClient.from_env()
        except ValueError:
            usda_client = None
        cached_lookup = CachedIngredientLookup(usda_client=usda_client)
        hybrid = SummaryHybridIngredientProvider(nutrition_db, cached_lookup)
        calculator = NutritionCalculator(hybrid)
        ingredients = [_nutrition_line_to_data_ingredient(l) for l in request.ingredients]
        draft = DataRecipe(
            id="_draft",
            name="_draft",
            ingredients=ingredients,
            cooking_time_minutes=0,
            instructions=[],
        )
        prof = calculator.calculate_recipe_nutrition(draft)
        servings = max(1, int(request.servings))
        micro: Dict[str, float] = {}
        if prof.micronutrients is not None:
            micro = _micronutrient_totals_dict(prof.micronutrients)
        return {
            "calories": float(prof.calories),
            "protein_g": float(prof.protein_g),
            "carbs_g": float(prof.carbs_g),
            "fat_g": float(prof.fat_g),
            "per_serving_calories": float(prof.calories) / servings,
            "per_serving_protein_g": float(prof.protein_g) / servings,
            "per_serving_carbs_g": float(prof.carbs_g) / servings,
            "per_serving_fat_g": float(prof.fat_g) / servings,
            "micronutrients": micro,
            "servings": servings,
        }
    except HTTPException:
        raise
    except Exception as exc:
        status_code, payload = map_exception_to_api_error(exc)
        return JSONResponse(status_code=status_code, content=payload)


@app.get("/api/v1/profile/schedule", response_model=ProfileScheduleWriteResponse)
def get_profile_schedule_endpoint() -> Any:
    """Return the authoritative persisted schedule in the same shape as PUT writes."""
    try:
        normalized_days = load_normalized_profile_schedule_days()
        return {"schedule_days": normalized_days}
    except Exception as exc:
        status_code, payload = map_exception_to_api_error(exc)
        return JSONResponse(status_code=status_code, content=payload)


@app.put("/api/v1/profile/schedule", response_model=ProfileScheduleWriteResponse)
async def put_profile_schedule_endpoint(request: Request) -> Any:
    """Persist canonical schedule_days into the existing profile YAML path."""
    try:
        payload = await request.json()
    except Exception:
        return JSONResponse(
            status_code=400,
            content={"error": {"code": "INVALID_REQUEST", "message": "Invalid request schema."}},
        )

    schedule_days, field_errors = _validate_schedule_days_payload(payload)
    if field_errors:
        return _profile_schedule_validation_error(field_errors)

    normalized_days = persist_profile_schedule_days(schedule_days)
    return {"schedule_days": normalized_days}


@app.put(
    "/api/v1/profile/pins/{day_index}/{slot_index}",
    response_model=ProfilePinUpsertResponse,
)
def put_profile_pin_endpoint(
    day_index: int = FastApiPath(..., ge=0),
    slot_index: int = FastApiPath(..., ge=0),
    body: ProfilePinUpsertRequest = ...,
) -> Any:
    try:
        recipe_id = body.recipe_id.strip()
        _validate_recipe_exists(recipe_id)
        pin = upsert_profile_pin(day_index=day_index, slot_index=slot_index, recipe_id=recipe_id)
        return {"pin": _profile_pin_to_dict(pin)}
    except Exception as exc:
        status_code, payload = map_exception_to_api_error(exc)
        return JSONResponse(status_code=status_code, content=payload)


@app.get("/api/v1/profile/pins", response_model=ProfilePinListResponse)
def list_profile_pins_endpoint() -> Any:
    try:
        pins = load_profile_pins()
        return {"pins": [_profile_pin_to_dict(pin) for pin in pins]}
    except Exception as exc:
        status_code, payload = map_exception_to_api_error(exc)
        return JSONResponse(status_code=status_code, content=payload)


@app.delete(
    "/api/v1/profile/pins/{day_index}/{slot_index}",
    response_model=ProfilePinDeleteResponse,
)
def delete_profile_pin_endpoint(
    day_index: int = FastApiPath(..., ge=0),
    slot_index: int = FastApiPath(..., ge=0),
) -> Any:
    try:
        deleted, pin = clear_profile_pin(day_index=day_index, slot_index=slot_index)
        return {
            "deleted": bool(deleted),
            "pin": _profile_pin_to_dict(pin) if pin is not None else None,
        }
    except Exception as exc:
        status_code, payload = map_exception_to_api_error(exc)
        return JSONResponse(status_code=status_code, content=payload)


@app.delete("/api/v1/profile/pins", response_model=ProfilePinsClearResponse)
def clear_profile_pins_endpoint() -> Any:
    try:
        cleared_count = clear_all_profile_pins()
        return {"cleared_count": int(cleared_count)}
    except Exception as exc:
        status_code, payload = map_exception_to_api_error(exc)
        return JSONResponse(status_code=status_code, content=payload)


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8000)
