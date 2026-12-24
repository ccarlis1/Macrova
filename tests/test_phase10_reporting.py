"""Phase 10: FM-4 diagnostics and success-path micronutrient warnings."""

from __future__ import annotations

import pytest

from src.data_layer.models import MicronutrientProfile, NutritionProfile
from src.planning.phase0_models import MealSlot, PlanningUserProfile, WeeklyTracker
from src.planning.phase10_reporting import (
    append_batch_tag_mismatch_warning,
    build_failure,
    build_micronutrient_soft_deficit_warning,
    build_report_fm_batch_conflict,
    build_report_fm4,
    fix_hint_for_code,
    normalize_planner_report,
    result_from_success,
)
from src.planning.phase0_models import Assignment


def _week_tracker(micro: MicronutrientProfile) -> WeeklyTracker:
    return WeeklyTracker(
        weekly_totals=NutritionProfile(0.0, 0.0, 0.0, 0.0, micronutrients=micro),
        days_completed=0,
        days_remaining=1,
    )


def _profile(tau: float, targets: dict, must_meet: list | None = None) -> PlanningUserProfile:
    return PlanningUserProfile(
        daily_calories=2000,
        daily_protein_g=100.0,
        daily_fat_g=(50.0, 80.0),
        daily_carbs_g=200.0,
        schedule=[[MealSlot("12:00", 2, "lunch")]],
        micronutrient_targets=targets,
        micronutrient_weekly_min_fraction=tau,
        micronutrient_must_meet=list(targets) if must_meet is None else must_meet,
    )


def test_fm4_required_uses_tau_floor_and_includes_full_req():
    D = 2
    profile = _profile(0.9, {"iron_mg": 100.0})
    wt = _week_tracker(MicronutrientProfile(iron_mg=0.0))
    report = build_report_fm4(wt, profile, D, max_daily_achievable=None)
    d0 = report["deficient_nutrients"][0]
    assert d0["nutrient"] == "iron_mg"
    assert d0["required"] == 180.0
    assert d0["full_req"] == 200.0


def test_success_merges_sodium_and_soft_deficit():
    D = 1
    profile = _profile(0.9, {"iron_mg": 10.0, "sodium_mg": 100.0})
    # Weekly sodium > 2 × daily RDI × D ⇒ sodium advisory; iron in soft band below full RDI.
    micro = MicronutrientProfile(iron_mg=9.0, sodium_mg=250.0)
    wt = _week_tracker(micro)
    result = result_from_success(
        [Assignment(0, 0, "r1")],
        {},
        wt,
        profile,
        D,
    )
    assert result.success
    assert result.warning is not None
    assert result.warning.get("type") == "sodium_advisory"
    assert "micronutrient_soft_deficit" in result.warning
    iron = next(x for x in result.warning["micronutrient_soft_deficit"] if x["nutrient"] == "iron_mg")
    assert iron["achieved"] == 9.0
    assert iron["min_req"] == 9.0
    assert iron["full_req"] == 10.0


def test_soft_deficit_empty_when_tau_strict():
    profile = _profile(1.0, {"iron_mg": 10.0})
    wt = _week_tracker(MicronutrientProfile(iron_mg=9.5))
    assert build_micronutrient_soft_deficit_warning(wt, profile, 1) == []


def test_soft_goal_below_target_is_reported_with_no_enforced_minimum():
    """A soft goal is reported at any τ; only a must-meet nutrient has a min_req."""
    profile = _profile(1.0, {"iron_mg": 10.0, "zinc_mg": 10.0}, must_meet=["zinc_mg"])
    wt = _week_tracker(MicronutrientProfile(iron_mg=4.0, zinc_mg=10.0))
    assert build_micronutrient_soft_deficit_warning(wt, profile, 1) == [
        {
            "nutrient": "iron_mg", "achieved": 4.0, "min_req": 0.0, "full_req": 10.0,
            "fraction_of_full": pytest.approx(0.4), "must_meet": False,
        }
    ]


def test_fm4_report_names_only_must_meet_nutrients():
    profile = _profile(1.0, {"iron_mg": 10.0, "zinc_mg": 10.0}, must_meet=["zinc_mg"])
    report = build_report_fm4(_week_tracker(MicronutrientProfile()), profile, 1)
    assert [d["nutrient"] for d in report["deficient_nutrients"]] == ["zinc_mg"]


def test_d1_soft_deficit_warning_on_success():
    """Finding 8 / F13a: τ < 1 at D=1 still emits micronutrient_soft_deficit."""
    D = 1
    profile = _profile(0.9, {"iron_mg": 10.0})
    micro = MicronutrientProfile(iron_mg=9.0)  # meets τ floor (9.0) but below full RDI
    wt = _week_tracker(micro)
    result = result_from_success([Assignment(0, 0, "r1")], {}, wt, profile, D)
    assert result.success
    assert result.warning is not None
    soft = result.warning.get("micronutrient_soft_deficit") or []
    assert any(e["nutrient"] == "iron_mg" for e in soft)


def test_mixed_nutrients_fm4_only_iron_deficient_soft_only_vitamin_c():
    """A: below τ-floor → FM-4 deficient only; B: in [min, full) → soft deficit; C: ≥ full → absent from both."""
    D = 1
    tau = 0.9
    targets = {"iron_mg": 10.0, "vitamin_c_mg": 100.0, "zinc_mg": 15.0}
    profile = _profile(tau, targets)
    micro = MicronutrientProfile(iron_mg=8.0, vitamin_c_mg=95.0, zinc_mg=20.0)
    wt = WeeklyTracker(
        weekly_totals=NutritionProfile(0.0, 0.0, 0.0, 0.0, micronutrients=micro),
        days_completed=0,
        days_remaining=1,
    )
    report = build_report_fm4(wt, profile, D, max_daily_achievable=None)
    deficient = report["deficient_nutrients"]
    assert len(deficient) == 1
    d_iron = deficient[0]
    assert d_iron["nutrient"] == "iron_mg"
    assert d_iron["required"] == 9.0
    assert d_iron["full_req"] == 10.0
    assert d_iron["deficit"] == pytest.approx(1.0)
    assert d_iron["achieved"] == 8.0

    soft = build_micronutrient_soft_deficit_warning(wt, profile, D)
    nutrients_soft = {e["nutrient"] for e in soft}
    assert nutrients_soft == {"vitamin_c_mg"}
    vc = next(s for s in soft if s["nutrient"] == "vitamin_c_mg")
    assert vc["achieved"] == 95.0
    assert vc["min_req"] == 90.0
    assert vc["full_req"] == 100.0
    assert "iron_mg" not in nutrients_soft
    assert "zinc_mg" not in nutrients_soft


def test_mixed_nutrients_success_warning_only_soft_band():
    """Iron & zinc at/above full RDI; only vitamin C in [τ×full, full)."""
    D = 1
    tau = 0.9
    targets = {"iron_mg": 10.0, "vitamin_c_mg": 100.0, "zinc_mg": 15.0}
    profile = _profile(tau, targets)
    micro = MicronutrientProfile(iron_mg=10.0, vitamin_c_mg=95.0, zinc_mg=20.0)
    wt = WeeklyTracker(
        weekly_totals=NutritionProfile(0.0, 0.0, 0.0, 0.0, micronutrients=micro),
        days_completed=1,
        days_remaining=0,
    )
    result = result_from_success(
        [Assignment(0, 0, "r1"), Assignment(0, 1, "r2")],
        {},
        wt,
        profile,
        D,
    )
    assert result.warning is not None
    assert "micronutrient_soft_deficit" in result.warning
    soft = result.warning["micronutrient_soft_deficit"]
    nutrients_soft = {e["nutrient"] for e in soft}
    assert nutrients_soft == {"vitamin_c_mg"}
    assert result.warning.get("type") != "sodium_advisory"


def test_macro_infeasible_failure_shape_and_fix_hint_snapshot():
    failure = build_failure(
        code="FM-MACRO-INFEASIBLE",
        slot_id="",
        date="day-2",
        details={
            "date": "day-2",
            "deltas": {"calories": -250.0, "protein_g": -20.0, "fat_g": -5.0, "carbs_g": -40.0},
            "constraint": "protein",
        },
    )
    assert failure == {
        "code": "FM-MACRO-INFEASIBLE",
        "message": "Macro targets are infeasible under current constraints.",
        "slot_id": "",
        "date": "day-2",
        "details": {
            "date": "day-2",
            "deltas": {"calories": -250.0, "protein_g": -20.0, "fat_g": -5.0, "carbs_g": -40.0},
            "constraint": "protein",
        },
        "fix_hint": "Daily macro targets are infeasible. Widen macro ranges or adjust meal constraints.",
    }


def test_batch_conflict_report_shape_and_fix_hint_snapshot():
    report = build_report_fm_batch_conflict(
        [
            {
                "slot_address": {"day_index": 0, "slot_index": 2},
                "existing_batch_id": "batch-a",
                "existing_recipe_id": "r1",
                "incoming_batch_id": "batch-b",
                "incoming_recipe_id": "r2",
            }
        ]
    )

    assert report == {
        "failure_mode": "FM-BATCH-CONFLICT",
        "batch_conflicts": [
            {
                "slot_address": {"day_index": 0, "slot_index": 2},
                "existing_batch_id": "batch-a",
                "existing_recipe_id": "r1",
                "incoming_batch_id": "batch-b",
                "incoming_recipe_id": "r2",
            }
        ],
        "failures": [
            {
                "code": "FM-BATCH-CONFLICT",
                "message": "Batch locks conflict for this slot.",
                "day_index": 0,
                "slot_index": 2,
                "slot_id": "day-1-slot-2",
                "date": "",
                "details": {
                    "batch_ids": ["batch-a", "batch-b"],
                    "date": "",
                    "slot_id": "day-1-slot-2",
                },
                "fix_hint": "Batch locks conflict for this slot. Remove one lock so only one batch assignment remains.",
            }
        ],
    }


def test_normalize_planner_report_maps_legacy_codes():
    fm1 = normalize_planner_report(
        failure_mode="FM-1",
        report={"unfillable_slots": [{"day": 0, "slot_index": 1, "eligible_recipe_count": 0}]},
    )
    assert fm1["failures"][0] == {
        "code": "FM-1",
        "message": "No feasible recipe candidates for this slot.",
        "day_index": 0,
        "slot_index": 1,
        "slot_id": "day-1-slot-1",
        "date": "day-1",
        "details": {"eligible_recipe_count": 0, "blocking_constraints": []},
        "fix_hint": fix_hint_for_code("FM-1"),
    }

    fm3 = normalize_planner_report(
        failure_mode="FM-3",
        report={
            "pinned_conflicts": [{"day": 0, "slot_index": 0, "recipe_id": "r1", "violation_type": "HC-1"}],
            "remaining_budget": {"calories": 0},
        },
    )
    assert fm3["failures"][0] == {
        "code": "FM-3",
        "message": "Pinned assignment conflicts with planner constraints.",
        "day_index": 0,
        "slot_index": 0,
        "slot_id": "day-1-slot-0",
        "date": "day-1",
        "details": {
            "recipe_id": "r1",
            "violation_type": "HC-1",
            "remaining_budget": {"calories": 0},
        },
        "fix_hint": fix_hint_for_code("FM-3"),
    }

    fm3_downstream = normalize_planner_report(
        failure_mode="FM-3",
        report={
            "pinned_conflicts": [
                {
                    "day": 0,
                    "slot_index": None,
                    "recipe_id": None,
                    "violation_type": "downstream",
                    "constraint": "calories",
                    "pinned_slots": [
                        {"slot_index": 0, "recipe_id": "r1", "source": "pin"},
                        {"slot_index": 1, "recipe_id": "r2", "source": "pin"},
                    ],
                }
            ],
            "remaining_budget": {"calories": -400.0},
        },
    )
    hit = fm3_downstream["failures"][0]
    assert hit["code"] == "FM-3"
    assert hit["slot_index"] is None
    assert hit["slot_id"] == ""
    assert hit["details"]["constraint"] == "calories"
    assert hit["details"]["violation_type"] == "downstream"
    assert hit["details"]["pinned_slots"] == [
        {"slot_index": 0, "recipe_id": "r1", "source": "pin"},
        {"slot_index": 1, "recipe_id": "r2", "source": "pin"},
    ]
    assert hit["fix_hint"] == fix_hint_for_code("FM-3")

    fm3_batch = normalize_planner_report(
        failure_mode="FM-3",
        report={
            "pinned_conflicts": [
                {
                    "day": 0,
                    "slot_index": None,
                    "recipe_id": None,
                    "violation_type": "downstream",
                    "constraint": "protein",
                    "pinned_slots": [
                        {
                            "slot_index": 0,
                            "recipe_id": "r1",
                            "source": "batch",
                            "batch_id": "b1",
                        },
                    ],
                }
            ],
            "remaining_budget": {},
        },
    )
    from src.planning.phase10_reporting import FM3_BATCH_FIX_HINT

    assert fm3_batch["failures"][0]["fix_hint"] == FM3_BATCH_FIX_HINT
    assert fm3_batch["failures"][0]["details"]["pinned_slots"][0]["source"] == "batch"
    assert fm3_batch["failures"][0]["details"]["pinned_slots"][0]["batch_id"] == "b1"

    fm4 = normalize_planner_report(
        failure_mode="FM-4",
        report={"deficient_nutrients": [{"nutrient": "iron_mg", "deficit": 1.0}]},
    )
    assert fm4["failures"][0] == {
        "code": "FM-4",
        "message": "Weekly micronutrient targets are infeasible with current constraints.",
        "details": {"deficient_nutrients": [{"nutrient": "iron_mg", "deficit": 1.0}]},
        "fix_hint": fix_hint_for_code("FM-4"),
    }

    fm5 = normalize_planner_report(
        failure_mode="FM-5",
        report={"attempts": 5, "backtracks": 2, "best_plan_violations": {"macro": True}},
    )
    assert fm5["failures"][0] == {
        "code": "FM-5",
        "message": "Planner stopped after reaching attempt limits.",
        "details": {
            "attempts": 5,
            "backtracks": 2,
            "search_exhaustive": False,
            "best_plan_violations": {"macro": True},
        },
        "fix_hint": fix_hint_for_code("FM-5"),
    }


def test_success_result_report_always_has_failures_list():
    D = 1
    profile = _profile(1.0, {"iron_mg": 10.0})
    wt = _week_tracker(MicronutrientProfile(iron_mg=10.0))
    result = result_from_success(
        [Assignment(0, 0, "r1")],
        {},
        wt,
        profile,
        D,
    )
    assert result.report.get("failures") == []
    assert isinstance(result.report["failures"], list)


def test_modern_failure_codes_stable_shape_snapshots():
    """Contract: code, message, details, fix_hint; slot fields when scoped."""
    tag_empty = build_failure(
        code="FM-TAG-EMPTY",
        day_index=0,
        slot_index=2,
        slot_id="day-1-slot-2",
        date="",
        details={"missing_tag": "keto", "recipe_count": 0},
    )
    assert tag_empty == {
        "code": "FM-TAG-EMPTY",
        "message": "No recipes satisfy required tag `keto` for this slot.",
        "day_index": 0,
        "slot_index": 2,
        "slot_id": "day-1-slot-2",
        "date": "",
        "details": {"missing_tag": "keto", "recipe_count": 0},
        "fix_hint": "No recipes match tag `keto`. Add one or relax constraints.",
    }

    batch_report = build_report_fm_batch_conflict(
        [
            {
                "slot_address": {"day_index": 1, "slot_index": 0},
                "existing_batch_id": "b1",
                "existing_recipe_id": "r1",
                "incoming_batch_id": "b2",
                "incoming_recipe_id": "r2",
            }
        ]
    )
    assert batch_report["failures"][0] == {
        "code": "FM-BATCH-CONFLICT",
        "message": "Batch locks conflict for this slot.",
        "day_index": 1,
        "slot_index": 0,
        "slot_id": "day-2-slot-0",
        "date": "",
        "details": {
            "batch_ids": ["b1", "b2"],
            "date": "",
            "slot_id": "day-2-slot-0",
        },
        "fix_hint": fix_hint_for_code("FM-BATCH-CONFLICT"),
    }

    macro = build_failure(
        code="FM-MACRO-INFEASIBLE",
        slot_id="",
        date="day-3",
        details={
            "date": "day-3",
            "deltas": {"calories": -100.0},
            "constraint": "protein",
        },
    )
    assert macro == {
        "code": "FM-MACRO-INFEASIBLE",
        "message": "Macro targets are infeasible under current constraints.",
        "slot_id": "",
        "date": "day-3",
        "details": {
            "date": "day-3",
            "deltas": {"calories": -100.0},
            "constraint": "protein",
        },
        "fix_hint": fix_hint_for_code("FM-MACRO-INFEASIBLE"),
    }


def test_batch_tag_mismatch_warning_appends_without_dropping_existing_report():
    report = append_batch_tag_mismatch_warning(
        {"failures": [], "warnings": [{"code": "EXISTING"}]},
        [
            {
                "batch_id": "batch-a",
                "recipe_id": "r1",
                "slot_address": {"day_index": 0, "slot_index": 0},
                "missing_required_tag_slugs": ["portable"],
            }
        ],
    )

    assert report["failures"] == []
    assert report["warnings"][0] == {"code": "EXISTING"}
    assert report["warnings"][1] == {
        "code": "BATCH_TAG_MISMATCH",
        "message": "Batch lock recipe does not satisfy slot required tags.",
        "details": [
            {
                "batch_id": "batch-a",
                "recipe_id": "r1",
                "slot_address": {"day_index": 0, "slot_index": 0},
                "missing_required_tag_slugs": ["portable"],
            }
        ],
    }
