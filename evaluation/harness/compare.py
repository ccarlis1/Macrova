"""Compare run_benchmark.py output with oracle labels and re-verify every returned plan.

Usage: .venv/bin/python evaluation/harness/compare.py  (writes results/compare.json)
"""
import json, os, sys
from pathlib import Path
REPO = Path(__file__).resolve().parents[2]; BENCH = REPO / "evaluation/benchmark"
sys.path.insert(0, str(REPO)); sys.path.insert(0, str(BENCH))
from src.llm.tag_repository import (
    load_canonical_recipe_tag_slugs,
    load_hard_eligible_recipe_tag_slugs,
)
from src.planning.phase4_scoring import MEAL_ROLE_SLUGS
from oracle import COOK_CAP, carbs_target, dietary_flag_exclusions, must_meet_targets
SP = Path(__file__).parent / "results"
LIB = {r["id"]: r for r in json.load(open(BENCH / "recipes.json"))["recipes"]}
HARD = load_hard_eligible_recipe_tag_slugs(str(BENCH / "recipe_tags.json"))
CANON = load_canonical_recipe_tag_slugs(str(BENCH / "recipe_tags.json"))
ALIASES = {"batch-cook": "meal-prep"}
SC = {s["id"]: s for s in json.load(open(BENCH / "scenarios.json"))["scenarios"]}


def verify(sc, plan):
    v = []
    p = sc["profile"]; days = sc["schedule_days"]; D = len(days)
    ex = {e.strip().lower() for e in p.get("excluded_ingredients") or []}
    ex |= set(dietary_flag_exclusions(p.get("dietary_flags")))
    iex = {e.strip().lower() for e in p.get("intent_excluded_ingredients") or []}
    pins = {(x["day_index"], x["slot_index"]): x["recipe_id"] for x in sc.get("pins") or []}
    locked = set()
    for b in sc.get("meal_prep_batches") or []:
        for a in b["assignments"]:
            pins[(a["day_index"], a["slot_index"])] = b["recipe_id"]
            locked.add((a["day_index"], a["slot_index"]))
    ks = sorted(plan, key=int)
    if len(ks) != D: v.append(f"plan has {len(ks)} days, expected {D}")
    tot = {}
    ws = []
    for di, k in enumerate(ks):
        day = days[di]; sol = plan[k]
        w = set()
        for wo in day.get("workouts") or []:
            w |= {wo["after_meal_index"] - 1, wo["after_meal_index"]}
        ws.append(w)
        if len(sol) != len(day["meals"]): v.append(f"d{di}: {len(sol)} meals vs {len(day['meals'])} slots")
        if len(set(sol)) != len(sol): v.append(f"d{di}: HC-2 duplicate")
        k4 = [0, 0, 0, 0]
        for si, rid in enumerate(sol):
            r = LIB[rid]; slot = day["meals"][si] if si < len(day["meals"]) else None
            pinned = (di, si) in pins
            if pinned and pins[(di, si)] != rid: v.append(f"d{di}s{si}: pin/lock not honored ({pins[(di,si)]} -> {rid})")
            names = {i["name"].strip().lower() for i in r["ingredients"]}
            if names & ex: v.append(f"d{di}s{si}: HC-1 {rid}")
            if names & iex and not names & ex: v.append(f"d{di}s{si}: SAFETY(intent) {rid}")
            if slot and not pinned:
                cap = COOK_CAP[slot["busyness_level"]]
                if cap is not None and r["cooking_time_minutes"] > cap: v.append(f"d{di}s{si}: HC-3 {rid} {r['cooking_time_minutes']}>{cap}")
                req = [ALIASES.get(t, t) for t in slot.get("required_tag_slugs") or []]
                miss = [t for t in req if t not in HARD.get(rid, set())]
                if miss: v.append(f"d{di}s{si}: HC-9 {rid} lacks {miss}")
            n = r["nutrition"]
            for i, f in enumerate(("calories", "protein_g", "carbs_g", "fat_g")): k4[i] += n[f]
            for m, val in n["micronutrients"].items(): tot[m] = tot.get(m, 0) + val
        kt, pt, ct = p["daily_calories"], p["daily_protein_g"], carbs_target(p)
        for lab, val, t in (("kcal", k4[0], kt), ("protein", k4[1], pt), ("carbs", k4[2], ct)):
            if not (t * 0.9 - 1e-6 <= val <= t * 1.1 + 1e-6): v.append(f"d{di}: {lab} {val:.0f} outside ±10% of {t:.0f}")
        fl, fh = p["daily_fat_g"]["min"], p["daily_fat_g"]["max"]
        if not (fl - 1e-6 <= k4[3] <= fh + 1e-6): v.append(f"d{di}: fat {k4[3]:.1f} outside [{fl},{fh}]")
        if p.get("max_daily_calories") and k4[0] > p["max_daily_calories"] + 1e-6: v.append(f"d{di}: HC-5 {k4[0]:.0f}>{p['max_daily_calories']}")
    for di in range(1, len(ks)):
        a = {r for s, r in enumerate(plan[ks[di-1]]) if s not in ws[di-1]}
        # Batch-locked slots aren't checked against the previous day (HC-8).
        b = {r for s, r in enumerate(plan[ks[di]]) if s not in ws[di] and (di, s) not in locked}
        if a & b: v.append(f"d{di-1}->d{di}: HC-8 repeat {sorted(a&b)}")
    tau = p.get("micronutrient_weekly_min_fraction", 1.0)
    for m, rdi in must_meet_targets(p).items():
        if tot.get(m, 0) < tau * rdi * D - 1e-6: v.append(f"micro {m} {tot.get(m,0):.1f} < floor {tau*rdi*D:.1f}")
    return v



def nutrient_coverage(sc, plan):
    """How much of each tracked goal the plan covers, floors aside.

    Returns ``{"mean": m, "short": {nutrient: fraction}}``. Each nutrient counts as
    min(1, total / (daily goal x days)), so a surplus never hides a gap, and τ is
    ignored because it only scales hard floors. None when nothing is tracked.
    """
    targets = {n: v for n, v in (sc["profile"].get("micronutrient_targets") or {}).items() if v > 0}
    # Sodium is a limit, not a goal to reach (spec 6.6), unless the scenario requires it.
    if "sodium_mg" not in sc["profile"].get("micronutrient_must_meet", targets):
        targets.pop("sodium_mg", None)
    if not targets:
        return None
    D = len(sc["schedule_days"])
    tot = {n: 0.0 for n in targets}
    for rids in plan.values():
        for rid in rids:
            micros = LIB[rid]["nutrition"]["micronutrients"]
            for n in targets:
                tot[n] += micros.get(n, 0.0)
    frac = {n: tot[n] / (v * D) for n, v in targets.items()}
    return {
        "mean": round(sum(min(1.0, f) for f in frac.values()) / len(frac), 4),
        "short": {n: round(f, 3) for n, f in frac.items() if f < 1.0 - 1e-9},
    }


def _slot_meal_type(meal: dict, slot_index: int, n_meals: int) -> str:
    """Resolve slot meal type the same way converters._meal_type_from_canonical does."""
    for t in meal.get("tags") or []:
        tl = str(t).strip().lower()
        if tl in MEAL_ROLE_SLUGS:
            return tl
    explicit = str(meal.get("meal_type") or "").strip().lower()
    if explicit in MEAL_ROLE_SLUGS:
        return explicit
    order = ("breakfast", "lunch", "dinner", "snack")
    if n_meals >= 3 and slot_index == 0:
        return "breakfast"
    if n_meals >= 3 and slot_index == n_meals - 1:
        return "dinner"
    if n_meals >= 3 and slot_index == n_meals // 2:
        return "lunch"
    return order[min(slot_index, 3)]


def _lunch_swap_feasible(sc, plan, day_key, slot_index, lunch_ids):
    """True if some other lunch-tagged recipe can replace plan[day_key][slot_index] and pass verify."""
    current = plan[day_key][slot_index]
    for rid in lunch_ids:
        if rid == current:
            continue
        swapped = {k: list(v) for k, v in plan.items()}
        swapped[day_key][slot_index] = rid
        if not verify(sc, swapped):
            return True
    return False


def meal_type_match_stats(results):
    """§4.3 metric: mismatch rates for planner-chosen slots with a known meal_type.

    Pins and meal-prep locks are excluded (assigned before scoring).

    A lunch mismatch is avoidable when some other lunch-tagged recipe in the
    pool can take that slot, with the rest of the plan unchanged, and the plan
    still passes ``verify`` (every hard constraint, daily windows, HC-8 and the
    horizon micronutrient floors). This is a lower bound: a mismatch that only a
    different whole plan avoids counts as unavoidable.
    """
    by_type = {m: {"known": 0, "mismatch": 0} for m in sorted(MEAL_ROLE_SLUGS)}
    known = mismatch = 0
    lunch_mismatches = 0
    avoidable_lunch = 0
    for r in results:
        if not r.get("success") or not r.get("plan"):
            continue
        sc = SC[r["id"]]
        pool_ids = list((sc.get("recipe_pool") or {}).get("recipe_ids") or [])
        lunch_in_pool = sorted(
            rid
            for rid in pool_ids
            if "lunch" in {str(t).strip().lower() for t in CANON.get(rid, set())}
        )
        pins = {(x["day_index"], x["slot_index"]) for x in sc.get("pins") or []}
        for b in sc.get("meal_prep_batches") or []:
            for a in b["assignments"]:
                pins.add((a["day_index"], a["slot_index"]))
        plan = r["plan"]
        days = sc["schedule_days"]
        for di_str, rids in plan.items():
            di = int(di_str)
            if di >= len(days):
                continue
            meals = days[di]["meals"]
            n = len(meals)
            for si, rid in enumerate(rids):
                if (di, si) in pins:
                    continue
                if si >= n:
                    continue
                mt = _slot_meal_type(meals[si], si, n)
                if mt not in MEAL_ROLE_SLUGS:
                    continue
                tags = {str(t).strip().lower() for t in CANON.get(rid, set())}
                known += 1
                by_type[mt]["known"] += 1
                if mt not in tags:
                    mismatch += 1
                    by_type[mt]["mismatch"] += 1
                    if mt == "lunch":
                        lunch_mismatches += 1
                        if _lunch_swap_feasible(sc, plan, di_str, si, lunch_in_pool):
                            avoidable_lunch += 1
    out = {
        "planner_slots_known": known,
        "planner_slots_mismatched": mismatch,
        "planner_mismatch_rate": (mismatch / known) if known else 0.0,
        "lunch_mismatches": lunch_mismatches,
        "avoidable_lunch_mismatches": avoidable_lunch,
        # Share of all planner-chosen lunch slots (compare with by_meal_type.lunch.mismatch_rate).
        "avoidable_lunch_slot_rate": (
            (avoidable_lunch / by_type["lunch"]["known"]) if by_type["lunch"]["known"] else 0.0
        ),
        "avoidable_share_of_lunch_mismatches": (
            (avoidable_lunch / lunch_mismatches) if lunch_mismatches else 0.0
        ),
        "by_meal_type": {
            mt: {
                "known": stats["known"],
                "mismatched": stats["mismatch"],
                "mismatch_rate": (
                    stats["mismatch"] / stats["known"] if stats["known"] else 0.0
                ),
            }
            for mt, stats in by_type.items()
        },
    }
    return out


def main():
    RES = json.load(open(SP / "results.json"))
    rows = []
    for r in RES:
        sc = SC[r["id"]]; e = sc["expected"]
        got = r.get("code")
        acc = set(e.get("acceptable_failure_codes") or []) | {e["primary_failure_code"] or "OK"}
        viol = verify(sc, r["plan"]) if r.get("plan") and r.get("success") else []
        exp = e["primary_failure_code"] or "OK"
        status = ("MATCH" if got == exp else "ACCEPTABLE" if got in acc else "MISMATCH")
        if got == "OK" and viol: status = "INVALID_PLAN" if status != "MISMATCH" else "MISMATCH+INVALID"
        rows.append(dict(id=r["id"], title=sc["title"], cats=sc["categories"], cls=e["class"], expected=exp, acceptable=sorted(acc),
                         got=got, status=status, viol=viol, tc=r.get("tc"), incomplete=r.get("incomplete"),
                         report_codes=r.get("report_codes"), report_first=r.get("report_first"), detail=r.get("detail"),
                         stage_exp=e["failure_stage"], oracle={k: v for k, v in (e.get("oracle") or {}).items() if k != "witness_plan"},
                         spec_notes=sc.get("spec_notes"), n_days=len(sc["schedule_days"]),
                         micro=bool(sc["profile"].get("micronutrient_targets")), pins=len(sc.get("pins") or []),
                         batches=len(sc.get("meal_prep_batches") or []), safety=sc.get("safety_expectation"),
                         coverage=nutrient_coverage(sc, r["plan"]) if r.get("plan") and r.get("success") else None))
    mt_stats = meal_type_match_stats(RES)
    # Keep compare.json as a list for backward compatibility with diff_results.py;
    # write meal-type stats alongside as meal_type_match.json.
    json.dump(rows, open(SP / "compare.json", "w"), indent=1)
    json.dump(mt_stats, open(SP / "meal_type_match.json", "w"), indent=1)
    from collections import Counter
    print(Counter(x["status"] for x in rows))
    bfast = mt_stats["by_meal_type"].get("breakfast", {})
    print(
        "meal_type_match: overall={:.1%} breakfast={:.1%} (n_bfast={})".format(
            mt_stats["planner_mismatch_rate"],
            bfast.get("mismatch_rate", 0.0),
            bfast.get("known", 0),
        )
    )
    covered = [x["coverage"] for x in rows if x["coverage"]]
    if covered:
        print("nutrient_coverage: mean={:.1%} over {} plans, {} with every goal met".format(
            sum(c["mean"] for c in covered) / len(covered), len(covered), sum(not c["short"] for c in covered)))
    for x in rows:
        if x["status"] not in ("MATCH", "ACCEPTABLE") or x["viol"]:
            print(f"{x['id']} [{x['cls']}] exp={x['expected']} got={x['got']} tc={x['tc']} {x['status']} cats={','.join(x['cats'])} D={x['n_days']} micro={x['micro']} pins={x['pins']} b={x['batches']}")
            for s in x["viol"][:4]: print("    V:", s)


if __name__ == "__main__":
    main()
