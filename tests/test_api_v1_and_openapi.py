"""v1 route parity, OpenAPI contract paths, recipe_ids, deterministic ingredients."""

import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock

from fastapi.testclient import TestClient

from src.api.server import PlanRequest, _filter_recipes_by_ids, app
from src.ingestion.usda_client import FoodDetailsResult, USDAClient
from src.planning.phase0_models import Assignment, DailyTracker
from src.planning.phase10_reporting import MealPlanResult

_REPO_ROOT = Path(__file__).resolve().parent.parent


def _openapi_components():
    return app.openapi()["components"]["schemas"]


def _schema_ref_name(schema: dict) -> str:
    if "$ref" in schema:
        return schema["$ref"].split("/")[-1]
    return ""


def test_openapi_export_check_passes_when_snapshot_current():
    result = subprocess.run(
        [sys.executable, "scripts/export_openapi.py", "--check"],
        cwd=_REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr or result.stdout


def test_openapi_includes_v1_contract_paths():
    schema = app.openapi()
    paths = schema["paths"]
    required = [
        "/api/v1/plan",
        "/api/v1/plan-from-text",
        "/api/v1/recipes",
        "/api/v1/recipes/sync",
        "/api/v1/recipes/{recipe_id}",
        "/api/v1/recipes/generate-validated",
        "/api/v1/recipes/tags/generate",
        "/api/v1/ingredients/match",
        "/api/v1/ingredients/search",
        "/api/v1/ingredients/resolve",
        "/api/v1/nutrition/summary",
        "/api/v1/llm/status",
        "/api/v1/profile/schedule",
        "/api/v1/profile/pins",
        "/api/v1/profile/pins/{day_index}/{slot_index}",
        "/api/v1/meal_prep_batches",
        "/api/v1/meal_prep_batches/{batch_id}",
        "/api/v1/starter_recipes",
        "/api/v1/starter_recipes/import",
        "/api/v1/micronutrient_defaults",
    ]
    missing = [p for p in required if p not in paths]
    assert not missing, f"missing paths: {missing}"


def test_openapi_profile_schedule_uses_schedule_days_response():
    schema = app.openapi()
    schedule = schema["paths"]["/api/v1/profile/schedule"]
    for method in ("get", "put"):
        response = schedule[method]["responses"]["200"]["content"]["application/json"]["schema"]
        assert response["$ref"] == "#/components/schemas/ProfileScheduleWriteResponse"
    props = _openapi_components()["ProfileScheduleWriteResponse"]["properties"]
    assert "schedule_days" in props


def test_openapi_profile_pins_contracts():
    schema = app.openapi()
    components = _openapi_components()
    pins = schema["paths"]["/api/v1/profile/pins"]
    assert (
        pins["get"]["responses"]["200"]["content"]["application/json"]["schema"]["$ref"]
        == "#/components/schemas/ProfilePinListResponse"
    )
    assert "pins" in components["ProfilePinListResponse"]["properties"]

    slot = schema["paths"]["/api/v1/profile/pins/{day_index}/{slot_index}"]
    assert (
        slot["put"]["responses"]["200"]["content"]["application/json"]["schema"]["$ref"]
        == "#/components/schemas/ProfilePinUpsertResponse"
    )
    pin_props = components["ProfilePinDto"]["properties"]
    for field in ("day_index", "slot_index", "recipe_id"):
        assert field in pin_props


def test_openapi_recipe_sync_and_detail_typed_fields():
    components = _openapi_components()
    sync_props = components["RecipeSyncItem"]["properties"]
    assert "default_servings" in sync_props
    assert "tag_slugs_by_type" in sync_props

    detail_props = components["RecipeDetailResponse"]["properties"]
    for field in ("default_servings", "tag_slugs_by_type", "is_meal_prep_capable"):
        assert field in detail_props


def test_openapi_planned_meal_metadata_fields():
    components = _openapi_components()
    meal_props = components["PlannedMeal"]["properties"]
    for field in ("slot_index", "source", "batch_id", "servings", "meal_type_match"):
        assert field in meal_props

    plan_response = components["PlanResponse"]
    daily_plans = plan_response["properties"]["daily_plans"]
    item_schema = daily_plans["items"]
    daily_plan_name = _schema_ref_name(item_schema)
    daily_plan = components[daily_plan_name]
    meals = daily_plan["properties"]["meals"]
    assert _schema_ref_name(meals["items"]) == "PlannedMeal"


def test_openapi_meal_prep_batch_response_fields():
    components = _openapi_components()
    batch_props = components["MealPrepBatchResponse"]["properties"]
    for field in (
        "id",
        "recipe_id",
        "total_servings",
        "assigned_servings",
        "remaining_servings",
        "cook_date",
        "status",
        "assignments",
    ):
        assert field in batch_props

    assignment_props = components["MealPrepAssignmentResponse"]["properties"]
    for field in ("day_index", "slot_index", "servings", "date", "slot_id"):
        assert field in assignment_props

    request_props = components["CreateMealPrepBatchRequest"]["properties"]
    for field in ("recipe_id", "total_servings", "cook_date", "assignments"):
        assert field in request_props


class _Recipe:
    def __init__(self, rid: str) -> None:
        self.id = rid
        self.name = rid


def test_filter_recipes_by_ids_preserves_order_and_subset():
    r1, r2, r3 = _Recipe("a"), _Recipe("b"), _Recipe("c")
    out = _filter_recipes_by_ids([r1, r2, r3], ["c", "a"])
    assert [x.id for x in out] == ["c", "a"]
    assert _filter_recipes_by_ids([r1, r2], None) == [r1, r2]


def test_openapi_includes_v1_core_paths():
    schema = app.openapi()
    paths = schema["paths"]
    required = [
        "/api/v1/plan",
        "/api/v1/plan-from-text",
        "/api/v1/recipes",
        "/api/v1/recipes/sync",
        "/api/v1/recipes/{recipe_id}",
        "/api/v1/recipes/generate-validated",
        "/api/v1/recipes/tags/generate",
        "/api/v1/ingredients/match",
        "/api/v1/ingredients/search",
        "/api/v1/ingredients/resolve",
        "/api/v1/nutrition/summary",
        "/api/v1/llm/status",
    ]
    missing = [p for p in required if p not in paths]
    assert not missing, f"missing paths: {missing}"


def test_openapi_plan_request_has_recipe_ids():
    schema = app.openapi()
    body = schema["paths"]["/api/v1/plan"]["post"]["requestBody"]["content"][
        "application/json"
    ]["schema"]
    # FastAPI 0.115+ may use $ref to components
    if "$ref" in body:
        ref_name = body["$ref"].split("/")[-1]
        plan_schema = schema["components"]["schemas"][ref_name]
    else:
        plan_schema = body
    props = plan_schema.get("properties", {})
    assert "recipe_ids" in props


def test_openapi_plan_request_has_max_daily_calories():
    schema = app.openapi()
    body = schema["paths"]["/api/v1/plan"]["post"]["requestBody"]["content"][
        "application/json"
    ]["schema"]
    if "$ref" in body:
        ref_name = body["$ref"].split("/")[-1]
        plan_schema = schema["components"]["schemas"][ref_name]
    else:
        plan_schema = body
    props = plan_schema.get("properties", {})
    assert "max_daily_calories" in props


def test_openapi_plan_requests_have_demographic():
    """Sprint 2 BE-17: optional ``demographic`` (daily ULs) on both plan request schemas."""
    components = _openapi_components()
    for name in ("PlanRequest", "PlanFromTextRequest"):
        props = components[name]["properties"]
        assert "demographic" in props, name
        assert "demographic" not in components[name].get("required", [])
        enums = [b.get("enum") for b in props["demographic"]["anyOf"] if "enum" in b]
        assert enums == [["adult_male", "adult_female", "pregnancy", "lactation"]]


def test_openapi_micronutrient_defaults_contract():
    """Sprint 2 BE-20: read-only per-demographic default micronutrient goals."""
    schema = app.openapi()
    get = schema["paths"]["/api/v1/micronutrient_defaults"]["get"]
    assert set(schema["paths"]["/api/v1/micronutrient_defaults"]) == {"get"}
    (param,) = get["parameters"]
    assert (param["name"], param["in"], param["required"]) == ("demographic", "query", True)
    assert param["schema"]["enum"] == ["adult_male", "adult_female", "pregnancy", "lactation"]
    ok = get["responses"]["200"]["content"]["application/json"]["schema"]
    assert _schema_ref_name(ok) == "MicronutrientDefaultsResponse"
    bad = get["responses"]["400"]["content"]["application/json"]["schema"]
    assert _schema_ref_name(bad) == "ApiErrorResponse"
    model = _openapi_components()["MicronutrientDefaultsResponse"]
    expected = {"demographic", "micronutrient_goals", "left_out", "upper_limits", "micronutrient_weekly_min_fraction"}
    assert set(model["properties"]) == expected
    assert set(model["required"]) == expected
    assert all(model["properties"][name].get("description") for name in expected)


def test_openapi_plan_response_includes_failure_codes():
    schema = app.openapi()
    components = schema["components"]["schemas"]
    assert "PlanFailure" in components
    failure_props = components["PlanFailure"]["properties"]
    for field in ("code", "message", "details", "fix_hint", "day_index", "slot_index"):
        assert field in failure_props

    failure_schema_text = str(components["PlanFailure"])
    for code in (
        "FM-TAG-EMPTY",
        "FM-BATCH-CONFLICT",
        "FM-MACRO-INFEASIBLE",
        "FM-1",
        "FM-3",
        "FM-4",
        "FM-5",
    ):
        assert code in failure_schema_text

    report_props = components["PlanReport"]["properties"]
    assert "failures" in report_props

    response_schema = schema["paths"]["/api/v1/plan"]["post"]["responses"]["200"][
        "content"
    ]["application/json"]["schema"]
    assert response_schema["$ref"] == "#/components/schemas/PlanResponse"
    plan_response = components["PlanResponse"]
    assert plan_response["properties"]["plan_status"]["enum"] == ["success", "partial", "failed"]


def test_api_v1_recipes_lists_same_as_legacy(monkeypatch):
    monkeypatch.setattr(
        "src.api.server.RecipeDB",
        lambda *_a, **_k: MagicMock(
            get_all_recipes=lambda: [_Recipe("r1"), _Recipe("r2")]
        ),
    )
    client = TestClient(app)
    legacy = client.get("/api/recipes")
    v1 = client.get("/api/v1/recipes")
    assert legacy.status_code == v1.status_code == 200
    assert legacy.json() == v1.json()


def test_ingredient_search_uses_usda_client(monkeypatch):
    mock_client = MagicMock(spec=USDAClient)
    mock_client.search_candidates.return_value = [
        {"fdcId": 123, "description": "Test food", "dataType": "SR Legacy"},
    ]
    monkeypatch.setattr("src.api.server.USDAClient.from_env", lambda **_k: mock_client)

    client = TestClient(app)
    resp = client.get("/api/v1/ingredients/search", params={"q": "egg"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["results"][0]["fdc_id"] == "123"
    mock_client.search_candidates.assert_called_once()
    call_kw = mock_client.search_candidates.call_args
    assert call_kw[0][0] == "egg"
    assert call_kw[1]["page_number"] == 1
    assert call_kw[1]["data_types"] == "all"


def test_ingredient_search_sr_legacy_only_query_param(monkeypatch):
    mock_client = MagicMock(spec=USDAClient)
    mock_client.search_candidates.return_value = []
    monkeypatch.setattr("src.api.server.USDAClient.from_env", lambda **_k: mock_client)

    client = TestClient(app)
    resp = client.get(
        "/api/v1/ingredients/search",
        params={"q": "chicken", "data_types": "sr_legacy_only"},
    )
    assert resp.status_code == 200
    assert mock_client.search_candidates.call_args[1]["data_types"] == "sr_legacy_only"


def test_ingredient_resolve_fdc_id(monkeypatch):
    raw = {"description": "Oats", "foodNutrients": []}

    mock_client = MagicMock(spec=USDAClient)
    mock_client.get_food_details.return_value = FoodDetailsResult(
        success=True,
        fdc_id=999,
        raw_payload=raw,
    )
    monkeypatch.setattr("src.api.server.USDAClient.from_env", lambda **_k: mock_client)

    client = TestClient(app)
    resp = client.post("/api/v1/ingredients/resolve", json={"fdc_id": 999})
    assert resp.status_code == 200
    body = resp.json()
    assert body["source"] == "usda"
    assert body["fdc_id"] == "999"
    assert body["name"] == "Oats"


def test_ingredient_resolve_local_missing_is_404():
    client = TestClient(app)
    resp = client.post(
        "/api/v1/ingredients/resolve",
        json={"name": "___not_an_ingredient___", "ingredient_source": "local"},
    )
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "NOT_FOUND"


def test_recipe_detail_returns_404_for_unknown_id():
    client = TestClient(app)
    resp = client.get("/api/v1/recipes/__no_such_recipe__")
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "NOT_FOUND"


def test_nutrition_summary_totals_match_local_db():
    client = TestClient(app)
    resp = client.post(
        "/api/v1/nutrition/summary",
        json={
            "servings": 2,
            "ingredients": [
                {"name": "cream of rice", "quantity": 100, "unit": "g"},
            ],
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    # Values from data/reference/ingredient_nutrition.json (cream of rice alias).
    assert body["calories"] == 370.0
    assert body["per_serving_calories"] == 185.0
    assert body["servings"] == 2
    assert body["protein_g"] == 6.3


def _summary_calories(line: dict) -> float:
    resp = TestClient(app).post(
        "/api/v1/nutrition/summary", json={"servings": 1, "ingredients": [line]}
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["calories"]


def test_nutrition_summary_counts_line_grams_per_unit():
    """BE-19 follow-up: a line that converts only via its own weight is counted."""
    # almonds: 579 kcal/100 g; the record has no ``cup`` conversion.
    assert _summary_calories({"name": "almonds", "quantity": 1, "unit": "cup"}) == 0.0
    calories = _summary_calories(
        {"name": "almonds", "quantity": 1, "unit": "cup", "grams_per_unit": 143}
    )
    assert abs(calories - 579.0 * 1.43) < 1e-6


def test_nutrition_summary_record_conversion_wins_over_line_weight():
    # almond butter unsalted: record tbsp = 16 g, 614 kcal/100 g.
    base = {"name": "almond butter unsalted", "quantity": 2, "unit": "tbsp"}
    without = _summary_calories(base)
    with_line = _summary_calories({**base, "grams_per_unit": 999})
    assert abs(without - 614.0 * 0.32) < 1e-6
    assert with_line == without


def test_nutrition_summary_rejects_non_positive_line_weight():
    resp = TestClient(app).post(
        "/api/v1/nutrition/summary",
        json={"ingredients": [{"name": "almonds", "quantity": 1, "unit": "cup", "grams_per_unit": 0}]},
    )
    assert resp.status_code == 400
    assert resp.json()["error"]["code"] == "INVALID_REQUEST"


def test_openapi_nutrition_line_has_grams_per_unit():
    props = _openapi_components()["NutritionIngredientLine"]["properties"]
    assert "grams_per_unit" in props
    assert props["grams_per_unit"].get("description")


def test_plan_request_model_accepts_recipe_ids():
    r = PlanRequest(
        daily_calories=2000,
        daily_protein_g=150.0,
        daily_fat_g_min=50.0,
        daily_fat_g_max=90.0,
        schedule={"07:00": 1},
        recipe_ids=["r1", "r2"],
    )
    assert r.recipe_ids == ["r1", "r2"]


def test_recipe_sync_writes_json_and_plan_sees_recipe(tmp_path, monkeypatch):
    recipes_file = tmp_path / "recipes.json"
    recipes_file.write_text('{"recipes": []}', encoding="utf-8")
    monkeypatch.setattr("src.api.server.recipes_path", str(recipes_file))
    # Sync always writes a tags_by_id entry (BE-19): keep it out of the committed tag store.
    monkeypatch.setattr("src.api.server.DEFAULT_TAG_PATH", str(tmp_path / "recipe_tags.json"))

    client = TestClient(app)
    rid = "00000000-0000-4000-8000-000000000001"
    sync_body = {
        "recipes": [
            {
                "id": rid,
                "name": "Sync Test Bowl",
                "ingredients": [
                    {"name": "cream of rice", "quantity": 100, "unit": "g"},
                ],
            }
        ]
    }
    sync_res = client.post("/api/v1/recipes/sync", json=sync_body)
    assert sync_res.status_code == 200
    assert sync_res.json()["synced_ids"] == [rid]

    data = recipes_file.read_text(encoding="utf-8")
    assert rid in data
    assert "Sync Test Bowl" in data
    assert "cream of rice" in data

    def _stub_plan_meals(planning_profile, recipe_pool, days):
        assert any(r.id == rid for r in recipe_pool), "synced recipe missing from planner pool"
        tracker = DailyTracker(
            calories_consumed=350.0,
            protein_consumed=7.5,
            fat_consumed=0.5,
            carbs_consumed=75.0,
            slots_assigned=1,
            slots_total=1,
        )
        return MealPlanResult(
            success=True,
            termination_code="TC-1",
            plan=[Assignment(0, 0, rid)],
            daily_trackers={0: tracker},
            stats={"attempts": 1, "backtracks": 0},
        )

    monkeypatch.setattr("src.api.server.plan_meals", _stub_plan_meals)

    plan_res = client.post(
        "/api/v1/plan",
        json={
            "daily_calories": 2000,
            "daily_protein_g": 150.0,
            "daily_fat_g_min": 50.0,
            "daily_fat_g_max": 90.0,
            "schedule": {"08:00": 3, "12:00": 3, "18:00": 3},
            "days": 1,
            "ingredient_source": "local",
            "recipe_ids": [rid],
        },
    )
    assert plan_res.status_code == 200
    body = plan_res.json()
    assert body.get("success") is True
    day0 = body["daily_plans"][0]
    names = {m.get("name") for m in day0.get("meals", [])}
    assert "Sync Test Bowl" in names


def test_llm_status_endpoint_reports_enabled(monkeypatch):
    monkeypatch.delenv("LLM_ENABLED", raising=False)
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.delenv("LLM_MODEL", raising=False)
    client = TestClient(app)
    res = client.get("/api/v1/llm/status")
    assert res.status_code == 200
    assert res.json() == {"enabled": False}

    monkeypatch.setenv("LLM_API_KEY", "sk-test-key-for-status-endpoint")
    monkeypatch.setenv("LLM_MODEL", "gpt-4o-mini")
    res_on = client.get("/api/v1/llm/status")
    assert res_on.status_code == 200
    assert res_on.json() == {"enabled": True}


def test_recipe_detail_ingredient_line_contract(tmp_path, monkeypatch):
    """Sprint 2 BE-21: detail lines carry real nutrition, conversions and an additive ``resolved``."""
    recipes_file = tmp_path / "recipes.json"
    recipes_file.write_text('{"recipes": []}', encoding="utf-8")
    monkeypatch.setattr("src.api.server.recipes_path", str(recipes_file))
    monkeypatch.setattr("src.api.server.DEFAULT_TAG_PATH", str(tmp_path / "recipe_tags.json"))

    client = TestClient(app)
    rid = "00000000-0000-4000-8000-0000000000b2"
    sync_body = {
        "recipes": [
            {
                "id": rid,
                "name": "Detail Contract Bowl",
                "ingredients": [{"name": "cream of rice", "quantity": 100, "unit": "g"}],
            }
        ]
    }
    assert client.post("/api/v1/recipes/sync", json=sync_body).status_code == 200

    detail = client.get(f"/api/v1/recipes/{rid}")
    assert detail.status_code == 200
    (line,) = detail.json()["ingredients"]
    assert set(line) == {
        "ingredient_id",
        "ingredient_name",
        "quantity",
        "unit",
        "calories_per_100g",
        "protein_per_100g",
        "carbs_per_100g",
        "fat_per_100g",
        "micronutrients_per_100g",
        "unit_conversions",
        "resolved",
    }
    assert line["resolved"] is True
    assert line["calories_per_100g"] > 0
    assert line["unit_conversions"]["g"] == 1.0


def test_openapi_recipe_save_routes_document_ingredient_quantity_required():
    """Sprint 2 BE-18: sync/create/update document the 422 INGREDIENT_QUANTITY_REQUIRED envelope."""
    import json as _json
    from pathlib import Path as _Path

    for schema in (app.openapi(), _json.loads(_Path("openapi/openapi.json").read_text(encoding="utf-8"))):
        paths = schema["paths"]
        for path, method in (
            ("/api/v1/recipes/sync", "post"),
            ("/api/v1/recipes", "post"),
            ("/api/v1/recipes/{recipe_id}", "put"),
        ):
            resp = paths[path][method]["responses"]["422"]
            assert "INGREDIENT_QUANTITY_REQUIRED" in resp["description"]
            ref = resp["content"]["application/json"]["schema"]["$ref"]
            assert ref == "#/components/schemas/ApiErrorResponse"


def test_openapi_recipe_save_line_grams_per_unit_and_unit_error_codes():
    """Sprint 2 BE-19: line ``grams_per_unit``, sync item tag fields and the 400 save codes."""
    import json as _json
    from pathlib import Path as _Path

    for schema in (app.openapi(), _json.loads(_Path("openapi/openapi.json").read_text(encoding="utf-8"))):
        comps = schema["components"]["schemas"]
        line = comps["RecipeSyncIngredientLine"]["properties"]
        assert "grams_per_unit" in line
        assert "grams_per_unit" not in comps["RecipeSyncIngredientLine"].get("required", [])
        item = comps["RecipeSyncItem"]
        for field in ("cuisine", "cost_level", "dietary_flags"):
            assert field in item["properties"]
            assert field not in item.get("required", [])
        assert "errors" in comps["RecipeSyncResponse"]["properties"]
        for path, method in (
            ("/api/v1/recipes/sync", "post"),
            ("/api/v1/recipes", "post"),
            ("/api/v1/recipes/{recipe_id}", "put"),
        ):
            resp = schema["paths"][path][method]["responses"]["400"]
            assert "UNIT_NOT_CONVERTIBLE" in resp["description"]
            assert "INGREDIENT_UNRESOLVED" in resp["description"]
            assert resp["content"]["application/json"]["schema"]["$ref"] == "#/components/schemas/ApiErrorResponse"


def test_openapi_sync_item_tag_slugs_description_says_time_is_derived():
    """BE-19 follow-up: the ``time`` type is derived from cooking time; a client value is ignored."""
    prop = _openapi_components()["RecipeSyncItem"]["properties"]["tag_slugs_by_type"]
    description = prop.get("description", "")
    assert "time" in description and "cooking_time_minutes" in description
    assert "ignored" in description
