"""Raise soft micronutrient coverage of a finished plan. Spec Section 6.8.

Soft goals never reject a plan, so the search can stop at one that leaves easy
gaps. This pass replaces one day at a time, always taking the replacement that
raises coverage most, until none helps. Whole days, not single meals: a meal that
closes a gap usually needs another to change with it to stay inside the macro windows.

After each replacement every hard rule still holds, pinned and batch-locked meals
stay put, and the plan matches no fewer meal types or preferred tags and uses no
fewer distinct recipes than before.

Pure function of planner inputs. Deterministic: days in order, combinations in
enumeration order (sorted recipe IDs), first best wins, bounded rounds.
"""

from __future__ import annotations

from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple

from src.data_layer.models import UpperLimits
from src.planning.failure_attribution import (
    _batch_slots_for_day,
    _day_signature,
    _enumerate_day,
    _micro_of_combo,
    _nonworkout_ids,
    _slot_options,
    _tracker_from_combo,
    _workout_slots_for_day,
    daily_validation,
)
from src.planning.micronutrient_policy import (
    MICRONUTRIENT_EPSILON,
    goals_to_reach,
    must_meet_targets,
    tau_from_profile,
    weekly_minimum_total,
)
from src.planning.phase0_models import Assignment, MealSlot, PlanningRecipe, PlanningUserProfile
from src.planning.phase4_scoring import meal_type_matches, preferred_slot_tag_matches

# Smallest rise in mean coverage worth changing a day for (0.1 percentage points).
MIN_COVERAGE_GAIN = 0.001
# Node budget per distinct day shape. A day that exceeds it uses single-meal swaps instead.
SWAP_ENUM_NODE_LIMIT = 500_000
MAX_REPLACEMENTS_PER_DAY = 3

Combo = Tuple[str, ...]


def improve_soft_coverage(
    assignments: List[Assignment],
    profile: PlanningUserProfile,
    recipe_pool: List[PlanningRecipe],
    schedule: List[List[MealSlot]],
    D: int,
    resolved_ul: Optional[UpperLimits],
) -> Optional[List[Combo]]:
    """Return each day's recipe ids after improving, or None when nothing changed.

    ``assignments`` must be a complete, valid plan. Coverage is the mean over all
    goals to reach (not limit-only sodium) of min(1, total / full goal), so must-meet nutrients count too
    and a replacement can't quietly trade them away.
    """
    goals_by_name = {n: v * D for n, v in sorted(goals_to_reach(profile).items())}
    must_meet = must_meet_targets(profile)
    if all(n in must_meet for n in goals_by_name):
        return None  # Nothing is soft; the search already enforced every floor.
    if profile.enable_primary_carb_downscaling or any(a.variant_index for a in assignments):
        return None  # Scaled variants carry their own nutrition, which this pass doesn't model.

    recipe_by_id = {r.id: r for r in recipe_pool}
    names = list(goals_by_name)
    per_unit = [1.0 / goals_by_name[n] for n in names]
    tau = tau_from_profile(profile)
    floors = [weekly_minimum_total(must_meet.get(n, 0.0), D, tau) for n in names]

    def coverage(totals: Sequence[float]) -> float:
        return sum(min(1.0, t * u) for t, u in zip(totals, per_unit)) / len(per_unit)

    def micros(combo: Combo) -> Tuple[float, ...]:
        return _micro_of_combo(recipe_by_id, combo, names)

    def preferences(d: int, combo: Combo) -> Tuple[int, int]:
        pairs = [(recipe_by_id[rid], schedule[d][s]) for s, rid in enumerate(combo)]
        return (
            sum(meal_type_matches(r, slot) is True for r, slot in pairs),
            sum(preferred_slot_tag_matches(r, slot) for r, slot in pairs),
        )

    slots: List[List[str]] = [[""] * len(schedule[d]) for d in range(D)]
    for a in assignments:
        slots[a.day_index][a.slot_index] = a.recipe_id
    plan: List[Combo] = [tuple(day) for day in slots]

    # HC-8: workout slots never count, and batch slots aren't checked against the day before.
    workout: List[Set[int]] = [_workout_slots_for_day(profile, schedule, d) for d in range(D)]
    unchecked: List[Set[int]] = [workout[d] | _batch_slots_for_day(profile, d) for d in range(D)]

    enumerated: Dict[str, Optional[List[Tuple[Combo, Tuple[float, ...]]]]] = {}
    day_combos: List[Optional[List[Tuple[Combo, Tuple[float, ...]]]]] = []
    for d in range(D):
        key = _day_signature(schedule, d, profile, ignore_pins=False)
        if key not in enumerated:
            found = _enumerate_day(
                recipe_pool, recipe_by_id, profile, schedule, d, resolved_ul,
                want_solutions=True, node_limit=SWAP_ENUM_NODE_LIMIT, nodes_so_far=0,
            )
            complete = not (found.capped or found.budget_hit)
            enumerated[key] = [(c, micros(c)) for c in found.solutions] if complete else None
        day_combos.append(enumerated[key])

    def single_meal_swaps(d: int) -> Iterable[Tuple[Combo, Tuple[float, ...]]]:
        options, _ = _slot_options(recipe_pool, profile, schedule, d, resolved_ul)
        for s, candidates in enumerate(options):
            for rid in candidates:
                if rid in plan[d]:
                    continue
                combo = plan[d][:s] + (rid,) + plan[d][s + 1:]
                tracker = _tracker_from_combo(recipe_by_id, combo, schedule, d, profile)
                if daily_validation(d, tracker, profile, resolved_ul)[0]:
                    yield combo, micros(combo)

    def best_replacement(current: float) -> Optional[Tuple[int, Combo]]:
        best: Optional[Tuple[float, int, Combo]] = None
        plan_micros = [micros(day) for day in plan]
        distinct = len({rid for day in plan for rid in day})
        for d in range(D):
            rest = [sum(m[i] for e, m in enumerate(plan_micros) if e != d) for i in range(len(names))]
            other_days = {rid for e, day in enumerate(plan) if e != d for rid in day}
            before = _nonworkout_ids(plan[d - 1], workout[d - 1]) if d > 0 else set()
            after = _nonworkout_ids(plan[d + 1], unchecked[d + 1]) if d + 1 < D else set()
            liked_now = preferences(d, plan[d])
            combos = day_combos[d]
            for combo, amounts in single_meal_swaps(d) if combos is None else combos:
                totals = [r + a for r, a in zip(rest, amounts)]
                gained = coverage(totals)
                if gained < current + MIN_COVERAGE_GAIN or (best is not None and gained <= best[0]):
                    continue
                if any(t < f - MICRONUTRIENT_EPSILON for t, f in zip(totals, floors)):
                    continue
                if before & _nonworkout_ids(combo, unchecked[d]) or after & _nonworkout_ids(combo, workout[d]):
                    continue
                if len(other_days.union(combo)) < distinct:
                    continue
                if any(new < old for new, old in zip(preferences(d, combo), liked_now)):
                    continue
                best = (gained, d, combo)
        return best[1:] if best is not None else None

    changed = False
    for _ in range(MAX_REPLACEMENTS_PER_DAY * D):
        current = coverage([sum(col) for col in zip(*(micros(day) for day in plan))])
        replacement = best_replacement(current)
        if replacement is None:
            break
        d, combo = replacement
        plan[d] = combo
        changed = True
    return plan if changed else None
