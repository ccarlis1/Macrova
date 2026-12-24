"""Soft micronutrient goals, must-meet floors and the coverage pass (spec 6.6, 6.8)."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from src.api.server import PlanRequest, _build_user_profile
from src.data_layer.models import MicronutrientProfile, NutritionProfile, UpperLimits
from src.data_layer.user_profile import UserProfileLoader
from src.planning import coverage_swaps
from src.planning.converters import convert_profile
from src.planning.coverage_swaps import improve_soft_coverage
from src.planning.micronutrient_policy import goals_to_reach
from src.planning.orchestrator import build_plan_request_from_profile
from src.planning.phase0_models import (
    Assignment,
    MealSlot,
    PlanningBatchLock,
    PlanningRecipe,
    PlanningUserProfile,
)
from src.planning.planner import plan_meals


def _recipe(rid, iron=0.0, vitamin_c=0.0, *, kcal=1000.0, tags=(), minutes=10):
    return PlanningRecipe(
        id=rid,
        name=rid,
        ingredients=[],
        cooking_time_minutes=minutes,
        nutrition=NutritionProfile(
            kcal, 50.0, 32.0, 125.0, micronutrients=MicronutrientProfile(iron_mg=iron, vitamin_c_mg=vitamin_c)
        ),
        canonical_tag_slugs=set(tags),
    )


def _slots(preferred=None):
    return [
        MealSlot("08:00", 2, "breakfast", preferred_tag_slugs=preferred),
        MealSlot("18:00", 2, "dinner"),
    ]


def _profile(days=1, targets=None, must_meet=(), pins=None, schedule=None):
    return PlanningUserProfile(
        daily_calories=2000,
        daily_protein_g=100.0,
        daily_fat_g=(50.0, 80.0),
        daily_carbs_g=250.0,
        schedule=schedule or [_slots() for _ in range(days)],
        pinned_assignments=pins or {},
        micronutrient_targets=targets or {},
        micronutrient_must_meet=list(must_meet),
    )


def _improve(profile, pool, plan, resolved_ul=None):
    assignments = [Assignment(d, s, rid) for d, day in enumerate(plan) for s, rid in enumerate(day)]
    return improve_soft_coverage(assignments, profile, pool, profile.schedule, len(plan), resolved_ul)


# --- Floors: soft by default, hard when must-meet ---


@pytest.mark.parametrize("days", [1, 2])
def test_unreachable_soft_goal_succeeds_and_reports_the_gap(days):
    pool = [_recipe(f"r{i}", iron=2.0) for i in range(4)]
    result = plan_meals(_profile(days, {"iron_mg": 10.0}), pool, days)
    assert result.success is True
    (gap,) = result.warning["micronutrient_soft_deficit"]
    assert gap["nutrient"] == "iron_mg"
    assert gap["fraction_of_full"] == pytest.approx(0.4)
    assert (gap["must_meet"], gap["min_req"]) == (False, 0.0)


@pytest.mark.parametrize("days", [1, 2])
def test_unreachable_must_meet_goal_fails_fm4_and_names_only_that_nutrient(days):
    pool = [_recipe(f"r{i}", iron=2.0) for i in range(4)]
    profile = _profile(days, {"iron_mg": 10.0, "vitamin_c_mg": 90.0}, must_meet=["iron_mg"])
    result = plan_meals(profile, pool, days)
    assert result.failure_mode == "FM-4"
    assert [n["nutrient"] for n in result.report["deficient_nutrients"]] == ["iron_mg"]


# --- Coverage pass ---


def test_pass_closes_a_gap_the_search_left():
    pool = [_recipe("a"), _recipe("b"), _recipe("rich", iron=10.0)]
    assert _improve(_profile(1, {"iron_mg": 10.0}), pool, [["a", "b"]]) in ([("a", "rich")], [("rich", "b")])


def test_pass_changes_two_meals_together_when_one_alone_breaks_the_macros():
    # "big" and "small" only fit the calorie window as a pair, so no single swap can use "big".
    pool = [_recipe("a"), _recipe("b"), _recipe("big", iron=10.0, kcal=1500.0), _recipe("small", kcal=500.0)]
    (day,) = _improve(_profile(1, {"iron_mg": 10.0}), pool, [["a", "b"]])
    assert set(day) == {"big", "small"}


def test_pass_does_nothing_when_every_goal_is_must_meet_or_untracked():
    pool = [_recipe("a", iron=5.0), _recipe("b", iron=5.0), _recipe("rich", iron=50.0)]
    assert _improve(_profile(1, {"iron_mg": 10.0}, must_meet=["iron_mg"]), pool, [["a", "b"]]) is None
    assert _improve(_profile(1), pool, [["a", "b"]]) is None


def test_pass_never_moves_pins_or_batches():
    pool = [_recipe("a"), _recipe("b"), _recipe("c"), _recipe("d"), _recipe("rich", iron=40.0)]
    profile = _profile(2, {"iron_mg": 10.0}, pins={(1, 0): "a"})
    profile.batch_locks = [PlanningBatchLock("batch", "b", 1, 1)]
    result = plan_meals(profile, pool, 2)
    chosen = {(a.day_index, a.slot_index): a.recipe_id for a in result.plan}
    assert chosen[(0, 0)] == "a" and chosen[(1, 1)] == "b"
    assert "rich" in chosen.values()


def test_pass_keeps_must_meet_floor():
    # Trading iron for vitamin C would raise mean coverage but break the iron floor.
    pool = [_recipe("a", iron=10.0), _recipe("b"), _recipe("c", vitamin_c=90.0), _recipe("d", vitamin_c=90.0)]
    profile = _profile(1, {"iron_mg": 10.0, "vitamin_c_mg": 90.0}, must_meet=["iron_mg"])
    (day,) = _improve(profile, pool, [["a", "b"]])
    assert "a" in day and set(day) & {"c", "d"}


def test_pass_respects_daily_upper_limit():
    pool = [_recipe("a"), _recipe("b"), _recipe("over", iron=50.0)]
    profile = _profile(1, {"iron_mg": 10.0})
    assert _improve(profile, pool, [["a", "b"]], UpperLimits(iron_mg=45.0)) is None
    assert _improve(profile, pool, [["a", "b"]], UpperLimits(iron_mg=60.0)) is not None


def test_pass_respects_no_repeat_on_consecutive_days():
    pool = [_recipe("a"), _recipe("b"), _recipe("c"), _recipe("rich", iron=10.0), _recipe("d")]
    plan = _improve(_profile(2, {"iron_mg": 10.0}), pool, [["a", "b"], ["c", "d"]])
    assert sum("rich" in day for day in plan) == 1
    assert not set(plan[0]) & set(plan[1])


@pytest.mark.parametrize("limit", [coverage_swaps.SWAP_ENUM_NODE_LIMIT, 0])
def test_pass_never_gives_up_meal_type_or_preferred_tags(monkeypatch, limit):
    monkeypatch.setattr(coverage_swaps, "SWAP_ENUM_NODE_LIMIT", limit)
    schedule = [_slots(preferred=["high-protein"])]
    profile = _profile(1, {"iron_mg": 10.0}, schedule=schedule)
    pool = [_recipe("a", tags=["breakfast", "high-protein"]), _recipe("b", tags=["dinner"]), _recipe("rich", iron=10.0)]
    assert _improve(profile, pool, [["a", "b"]]) is None
    pool.append(_recipe("rich_dinner", iron=10.0, tags=["dinner"]))
    assert _improve(profile, pool, [["a", "b"]]) == [("a", "rich_dinner")]


def test_pass_never_reduces_variety():
    # Repeating "rich" on days 1 and 3 is allowed by HC-8 but would drop a distinct recipe.
    pool = [_recipe(r) for r in "abcde"] + [_recipe("rich", iron=10.0)]
    before = [["rich", "a"], ["b", "c"], ["d", "e"]]
    assert _improve(_profile(3, {"iron_mg": 10.0}), pool, before) is None


def test_day_too_large_to_enumerate_falls_back_to_single_meals(monkeypatch):
    monkeypatch.setattr(coverage_swaps, "SWAP_ENUM_NODE_LIMIT", 0)
    pool = [_recipe("a"), _recipe("b"), _recipe("rich", iron=10.0)]
    (day,) = _improve(_profile(1, {"iron_mg": 10.0}), pool, [["a", "b"]])
    assert "rich" in day


def test_result_totals_match_the_improved_plan_and_are_repeatable():
    pool = [_recipe(f"r{i}", iron=float(i), vitamin_c=float(20 - i)) for i in range(8)]
    profile = _profile(3, {"iron_mg": 12.0, "vitamin_c_mg": 30.0})
    first, second = plan_meals(profile, pool, 3), plan_meals(profile, pool, 3)
    assert first.plan == second.plan
    iron = {r.id: r.nutrition.micronutrients.iron_mg for r in pool}
    assert first.weekly_tracker.weekly_totals.micronutrients.iron_mg == pytest.approx(
        sum(iron[a.recipe_id] for a in first.plan)
    )
    assert first.weekly_tracker.days_completed == 3
    for d, tracker in first.daily_trackers.items():
        assert tracker.used_recipe_ids == {a.recipe_id for a in first.plan if a.day_index == d}


# --- The field reaches the planner from every entry point ---

_BASE = dict(
    daily_calories=2000, daily_protein_g=100.0, daily_fat_g_min=50.0, daily_fat_g_max=80.0, schedule={"12:00": 2}
)


def test_api_field_reaches_the_planner_and_defaults_to_soft():
    goals = {"iron_mg": 18.0, "fiber_g": 30.0}
    for sent, expected in ({}, []), ({"micronutrient_must_meet": ["iron_mg"]}, ["iron_mg"]):
        profile, _ = _build_user_profile(PlanRequest(**_BASE, micronutrient_goals=goals, **sent))
        assert convert_profile(profile, days=2).micronutrient_must_meet == expected


@pytest.mark.parametrize("goals", [None, {"fiber_g": 30.0}, {"iron_mg": 0}])
def test_api_rejects_must_meet_without_a_goal(goals):
    with pytest.raises(ValidationError, match="micronutrient_must_meet needs a goal above 0.*iron_mg"):
        PlanRequest(**_BASE, micronutrient_goals=goals, micronutrient_must_meet=["iron_mg"])


def test_yaml_field_loads_travels_to_http_and_skips_entries_without_a_goal(tmp_path, capsys):
    path = tmp_path / "profile.yaml"
    path.write_text(
        "nutrition_goals:\n  daily_calories: 2000\n  daily_protein_g: 100\n  daily_fat_g: {min: 50, max: 80}\n"
        "schedule: {'12:00': 2}\npreferences: {}\n"
        "micronutrient_goals: {iron_mg: 18}\nmicronutrient_must_meet: [iron_mg, zinc_mg]\n"
    )
    profile = UserProfileLoader(str(path)).load()
    assert profile.micronutrient_must_meet == ["iron_mg"]
    assert "zinc_mg" in capsys.readouterr().err
    assert build_plan_request_from_profile(profile, [], [], None, days=1)["micronutrient_must_meet"] == ["iron_mg"]


# --- Sodium is a limit, not a goal to reach (spec 6.6) ---


def _salty(rid, sodium, iron=0.0):
    r = _recipe(rid, iron=iron)
    r.nutrition.micronutrients.sodium_mg = sodium
    return r


def test_low_sodium_is_not_a_shortfall():
    pool = [_salty(f"r{i}", 100.0, iron=2.0) for i in range(4)]
    result = plan_meals(_profile(1, {"sodium_mg": 1500.0, "iron_mg": 10.0}), pool, 1)
    assert result.success is True
    assert [w["nutrient"] for w in result.warning["micronutrient_soft_deficit"]] == ["iron_mg"]


def test_high_sodium_still_gets_the_advisory():
    pool = [_salty(f"r{i}", 2000.0) for i in range(4)]
    result = plan_meals(_profile(1, {"sodium_mg": 1500.0}), pool, 1)
    assert result.success is True
    assert result.warning["type"] == "sodium_advisory"


def test_must_meet_sodium_is_still_enforced():
    pool = [_salty(f"r{i}", 100.0) for i in range(4)]
    result = plan_meals(_profile(1, {"sodium_mg": 1500.0}, must_meet=["sodium_mg"]), pool, 1)
    assert (result.success, result.failure_mode) == (False, "FM-4")


def test_coverage_pass_does_not_add_salt():
    pool = [_salty("a", 100.0), _salty("b", 100.0), _salty("salty", 1500.0)]
    assert _improve(_profile(1, {"sodium_mg": 1500.0}), pool, [["a", "b"]]) is None
    assert _improve(_profile(1, {"sodium_mg": 1500.0, "iron_mg": 1.0}), pool, [["a", "b"]]) is None


@pytest.mark.parametrize("must_meet", [(), ("sodium_mg",)])
def test_goals_to_reach_counts_sodium_only_when_must_meet(must_meet):
    profile = _profile(1, {"sodium_mg": 1500.0, "iron_mg": 8.0, "zinc_mg": 0.0}, must_meet=must_meet)
    assert goals_to_reach(profile) == ({"sodium_mg": 1500.0, "iron_mg": 8.0} if must_meet else {"iron_mg": 8.0})
