# Meal Plan Formal Algorithm Specification

  

**Specification Signature:** v3

**Scope:** Steps 3 and 4 of next-steps.md (retired; current roadmap: [EXECUTION_ROADMAP.md](../EXECUTION_ROADMAP.md)) — micronutrient-aware scoring, daily tracking, validation, pinned meal slots, and multi-day backtracking (up to 7 days).

  

**Authoritative References:** [planner-rules.md](planner-rules.md), [reasoning-logic.md](reasoning-logic.md), [nutrition-knowledge.md](../product/nutrition-knowledge.md), next-steps.md (retired; current roadmap: [EXECUTION_ROADMAP.md](../EXECUTION_ROADMAP.md)).

  

**Convention:** This document uses "shall" for normative requirements and "should" for recommendations. Items marked **REQUIRES CLARIFICATION** denote underspecified behavior in the authoritative references that must be resolved before implementation. Planner-facing slot addresses use the canonical `SlotAddress = (day_index, slot_index)`, where both indexes are zero-based. When older mathematical prose uses day ordinals (`d = 1, ..., D`), implementations shall convert to `day_index = d - 1` at API and report boundaries.

  

---

  

## 1. Problem Definition

  

Given a user profile U, a finite recipe pool R, and a planning horizon of D days (1 ≤ D ≤ 7), produce a complete meal plan P that assigns exactly one recipe to every meal slot across all D days such that:

  

1. Every hard constraint (Section 4) is satisfied.

2. Each day's macronutrient totals fall within defined tolerances of the daily targets.

3. Each day's micronutrient totals do not exceed any applicable Upper Tolerable Intake (UL).

4. The aggregate of all micronutrients across the D planned days meets or exceeds the **prorated minimum micronutrient requirement** for each **must-meet** micronutrient (`U.micronutrient_must_meet`, Section 2.1): **τ × daily_RDI × D**, where **τ = `U.micronutrient_weekly_min_fraction` ∈ (0, 1]** (default **1.0**; see Section 2.1 / 6.6). When τ = 1.0 this matches the legacy “full prorated RDI” requirement. Every other tracked micronutrient is a **soft goal**: a shortfall is reported and never makes a plan invalid.

5. Among all valid plans, the plan selected is the one found first by the search strategy (Section 6), which uses a score-maximizing heuristic at every decision point, after the coverage pass (Section 6.8) when any tracked micronutrient is soft.

  

The algorithm is **deterministic**: identical inputs shall produce identical output. The algorithm uses a **greedy** selection strategy with **chronological backtracking** to explore the assignment space.

  

---

  

## 2. Inputs

  

### 2.1 User Profile (U)

  

| Field | Type | Description |

|---|---|---|

| `daily_calories` | int | Daily calorie target (kcal) |

| `daily_protein_g` | float | Daily protein target (grams) |

| `daily_fat_g` | (float, float) | Daily fat range (min, max) in grams |

| `daily_carbs_g` | float | Daily carbohydrate target (grams); derived as `(daily_calories - protein*4 - fat_median*9) / 4`; if that is negative, `fat_min` replaces `fat_median` (D9). Never an input. |

| `max_daily_calories` | Optional[int] | Hard daily calorie ceiling (Calorie Deficit Mode). When set, any day exceeding this value is invalid. |

| `schedule` | see 2.1.1 | Ordered meal slot definitions per day |

| `excluded_ingredients` | List[str] | Ingredients that shall never appear in any assigned recipe (see Section 4, HC-1). At the planner boundary this list is built from **allergies** (expanded by allergen class) plus **disliked_foods** (exact names). After expansion, HC-1 matching is exact normalized name match against recipe ingredient names. |

| `liked_foods` | List[str] | Ingredients the user prefers. Used as a tie-breaking signal (see Section 7.1), not as a scoring component. |

| `demographic` | str | Demographic category for UL reference lookup (e.g., `adult_male`) |

| `upper_limits_overrides` | Optional[Dict[str, float]] | Per-nutrient UL overrides (replaces reference value for that nutrient) |

| `pinned_assignments` | Dict[SlotAddress, recipe_id] | Meal slots with mandatory recipe assignments (Section 4, HC-6). Legacy day-ordinal formats shall be normalized to canonical `(day_index, slot_index)` at the planner boundary. |

| `batch_locks` | List[PlanningBatchLock] | Planner-facing meal-prep locks addressed by canonical `SlotAddress = (day_index, slot_index)`. Locks are normalized into effective pins before search and have precedence over explicit pins. |

| `micronutrient_targets` | Dict[str, float] | Daily RDI targets for each tracked micronutrient, keyed by nutrient name. Only nutrients present in this dictionary participate in scoring, carryover tracking, and shortfall reporting. Nutrients the user does not wish to track (e.g., Vitamin D if obtained via supplementation) are simply omitted. |

| `micronutrient_must_meet` | List[str] | Tracked micronutrients whose weekly floor is a hard constraint. Default empty: every goal is soft. Each entry shall have a target above 0 in `micronutrient_targets`; the API rejects one that doesn't, and the YAML loader skips it with a warning. |

| `micronutrient_weekly_min_fraction` | float | **τ.** Minimum fraction of the prorated weekly RDI (`daily_RDI × D`) that must be met for each **must-meet** micronutrient at plan completion. Must lie in **(0, 1]**; default **1.0**. Invalid values (τ ≤ 0 or τ > 1) shall be rejected at profile load. A **warning** should be logged if τ < 0.85 (product policy). |

| `activity_schedule` | Dict[str, str] | Activity entries (e.g., workout times) used to derive activity context per slot |

| `enable_primary_carb_downscaling` | bool | Optional. Default `false`. When `true`, enables the Primary Carb Downscaling operator (Section 6.7), which generates reduced-carb variants of candidate recipes to avoid calorie-overflow backtracking. |

| `max_scaling_steps` | int | Optional. Default 4. Maximum number of scaled variants generated per eligible recipe per decision point. Only relevant when `enable_primary_carb_downscaling = true`. Must satisfy `max_scaling_steps × scaling_step_fraction < 1.0`. |

| `scaling_step_fraction` | float | Optional. Default 0.10. Each scaling step reduces the primary carb source quantity by this fraction of the original. Only relevant when `enable_primary_carb_downscaling = true`. Must satisfy `max_scaling_steps × scaling_step_fraction < 1.0`. |

  

**Validity rules (macro targets):** A profile is **invalid** and shall be rejected before planning with `INVALID_REQUEST` (HTTP 400 on `/api/v1/plan`, with `details.reason`) if any of the following holds:

1. `daily_calories ≤ 0`, `daily_protein_g < 0`, or `daily_fat_g.min < 0`
2. `daily_fat_g.min > daily_fat_g.max` (the backend shall reject, not silently swap)
3. Derived `daily_carbs_g < 0` after the fat-minimum fallback, i.e. `daily_calories - protein*4 - fat_min*9 < 0`

A profile whose carbs are negative at the fat median but non-negative at the fat minimum is **valid** and plans against the fat-minimum carb target (e.g. 2,000 kcal / 150 g protein / fat 150–170 g → 12.5 g). Very low but non-negative derived carbs (e.g. keto-style targets around 20–30 g) remain **valid**; if the recipe pool cannot meet them the planner reports FM-2. Exactly **0 g** derived carbs is valid; note that the ±10% carb tolerance then becomes a 0 g window (only carb-free days pass). An absolute tolerance floor for small carb targets is a separate follow-up.

Reason codes include `NON_POSITIVE_CALORIES`, `NEGATIVE_PROTEIN`, `NEGATIVE_FAT_MIN`, `FAT_RANGE_INVERTED`, and `NEGATIVE_CARBS_DERIVED`. Implementations centralize this check (`validate_macro_targets`) so the API, YAML loader, and plan-from-text mapper cannot diverge.

  

**Design note — `excluded_ingredients`:** The API and user profile keep separate `allergies` and `disliked_foods` lists. At profile conversion, allergies are expanded via `data/reference/allergen_classes.json` (class terms → member ingredient names); disliked foods are appended unchanged. Both become hard exclusions in `excluded_ingredients`, but only allergies receive class expansion (reconciliation Q10 / C6). Unmatched terms and unclassified pool ingredients surface as warnings; they do not reject the request.

  

**Design note — `micronutrient_targets`:** This field replaces a prior `nutrient_exemptions` list. Rather than tracking all known micronutrients and exempting some, the system only tracks what the user explicitly targets. If a micronutrient is not relevant to the user's dietary goals (e.g., Vitamin D obtained from sun/supplementation), it is omitted from this dictionary and the algorithm has no awareness of it for scoring or validation purposes. UL enforcement (Section 4, HC-4) is independent — a nutrient may have a UL even if it is not in `micronutrient_targets`.

  

**Design note — `micronutrient_must_meet`:** Requiring every tracked nutrient made most requests with a full nutrient list fail, although a plan close to every goal existed. Goals are therefore soft unless the user marks them must-meet. Soft goals still drive scoring (Section 8.4) and the coverage pass (Section 6.8), and each shortfall is reported (Section 6.6). Macros, exclusions, pins and ULs are unaffected.

  

**Design note — `micronutrient_weekly_min_fraction` (τ):** τ scales only the **RDI minimum** path (weekly validation, FC-4, carryover pressure, FM-4 / soft-deficit reporting). It shall **not** scale UL checks (HC-4, FC-3) or macro ±10% rules. Implementations should centralize formulas for `τ × daily_RDI × …` so feasibility and final acceptance cannot diverge (see `planner-rules.md`).

  

#### 2.1.1 Schedule Structure

  

The schedule defines, for each day in the planning horizon, an ordered sequence of meal slots. Each day may define a distinct set of meal slots (e.g., weekday vs. weekend schedules). Each slot is defined by:

  

| Field | Type | Description |

|---|---|---|

| `time` | str (HH:MM) | Scheduled meal time |

| `busyness_level` | int (1–4) | Cooking time constraint for this slot |

| `meal_type` | str | Soft scoring hint (e.g., "breakfast", "lunch", "snack", "dinner"). A recipe tagged with the same meal-role slug receives a bounded `MealTypeBonus`; mismatch never rejects a candidate. Strict slots opt in via `required_tag_slugs`. |

| `required_tag_slugs` | Optional[List[str]] | Canonical tag slugs that candidates for this slot must satisfy, unless the slot is resolved by a higher-precedence batch lock or pin. |

| `preferred_tag_slugs` | Optional[List[str]] | Canonical tag slugs used as soft scoring/ordering hints only. They shall not hard-reject a candidate. |

  

Meal slots within a day are ordered chronologically by `time`. The ordering is strict and deterministic (Source: planner-rules.md — "Meal slots are ordered and deterministic").

  

The maximum number of meal slots per day is **8**. A day with zero slots is not permitted (every day in the planning horizon must have at least one slot).

  

#### 2.1.2 Derived Slot Attributes

  

For each meal slot, the following attributes are derived from the user profile and schedule at plan time (not stored as input):

  

- **`activity_context`**: A set drawn from {`pre_workout`, `post_workout`, `sedentary`, `overnight_fast_ahead`}, derived as:

- `pre_workout`: a workout begins within 2 hours after this slot's time

- `post_workout`: a workout ended within 3 hours before this slot's time

- `sedentary`: no workout within the above windows

- `overnight_fast_ahead`: the time until the next meal slot (or end of day) exceeds 4 hours, OR the slot is the last slot of the day and the overnight fast is ≥ 12 hours

- (Source: reasoning-logic.md, Step 1)

- **Note:** A slot may carry multiple context flags simultaneously (e.g., `post_workout` AND `overnight_fast_ahead`).

  

- **`is_workout_slot`**: Boolean, derived as `true` if `activity_context` contains `pre_workout` or `post_workout`; `false` otherwise. Used by HC-8 (consecutive-day repetition constraint).

  

- **`time_until_next_meal`**: Duration in hours until the next meal slot on the same day, or until the first slot of the next day if this is the last slot.

  

- **`satiety_requirement`**: One of {`high`, `moderate`}, derived as:

- `high`: if `time_until_next_meal` > 4 hours OR overnight fast ≥ 12 hours

- `moderate`: otherwise

- (Source: reasoning-logic.md, Rule 4)

  

- **`cooking_time_max`**: Maximum cooking time in minutes, derived from `busyness_level`:

- 1 → 5 minutes

- 2 → 15 minutes

- 3 → 30 minutes

- 4 → no upper bound

- (Source: reasoning-logic.md, Rule 3)

  

### 2.2 Recipe Pool (R)

  

A finite, non-empty set of Recipe objects. Each recipe r ∈ R has:

  

| Field | Type | Description |

|---|---|---|

| `id` | str | Unique identifier |

| `name` | str | Recipe name |

| `ingredients` | List[Ingredient] | Ingredient list; "to taste" ingredients have `is_to_taste=True` and are excluded from nutrition |

| `cooking_time_minutes` | int | Total preparation and cooking time |

| `nutrition` | NutritionProfile | Pre-computed macronutrient and micronutrient totals (excluding "to taste" ingredients) |

| `primary_carb_contribution` | Optional[NutritionProfile] | Conditional. Present when `enable_primary_carb_downscaling = true` and the recipe possesses a primary carb source. Stores the precomputed nutritional contribution of the primary carb source ingredient at its original quantity. Used by the scaling operator (Section 6.7.4) for variant nutrition recalculation. |

| `canonical_tag_slugs` | Set[str] | Canonical per-recipe tag slugs loaded from `recipe_tags.json` / `tags_by_id`. This is the planner tag payload; legacy `Recipe.tags` shall not be used for planner decisioning. |

| `hard_eligible_tag_slugs` | Optional[Set[str]] | Subset of `canonical_tag_slugs` eligible for hard slot constraints. When present, required-tag matching shall use this set to exclude quarantined/proposed or rejected LLM tags. |

  

**Input Assumption:** All recipe nutrition profiles are pre-computed before the algorithm begins. The algorithm does not perform nutrition calculation during planning; it reads nutrition as a property of each recipe.

  

**Ingredient Classification for Carb Scaling:** When `enable_primary_carb_downscaling` is `true`, each ingredient in a recipe may be classified as a **scalable carb source** if its normalized name matches an entry in one of two maintained reference lists:

  

- **Rice variants:** rice, white rice, brown rice, jasmine rice, basmati rice, cream of rice, wild rice, and similar cultivar-specific names.

- **Potato variants:** potato, potatoes, sweet potato, sweet potatoes, russet potato, gold potato, yukon gold potato, red potato, and similar cultivar-specific names.

  

The exhaustive lists are maintained as reference data (see Section 2.3). An ingredient not on either list is not eligible for scaling regardless of its carbohydrate content.

  

Within a recipe, the **primary carb source** is defined as the single scalable carb source ingredient that contributes the most carbohydrate grams to the recipe's total nutrition. If no ingredient qualifies, the recipe has no primary carb source and is ineligible for scaling. If a recipe contains multiple scalable carb source ingredients, only the single highest-carbohydrate contributor is designated as primary; the others are not scaled. Ingredients marked `is_to_taste = true` are excluded from consideration.

  

**Primary Carb Contribution data requirement:** Recipes eligible for Primary Carb Downscaling shall include a precomputed field `primary_carb_contribution` of type `NutritionProfile` (or equivalent nutritional vector), representing the full nutritional contribution (calories, protein, fat, carbs, and all micronutrients) of the primary carb source ingredient at its original quantity. This field is precomputed prior to planner execution and stored alongside the recipe's total `nutrition` profile. Recipes that do not possess a primary carb source (Section 2.2) need not include this field. The algorithm reads `primary_carb_contribution` as input; it does not derive it at planning time.

  

### 2.3 Reference Data

  

- **Upper Tolerable Intake (UL) Table:** Daily ULs by demographic, loaded from `data/reference/ul_by_demographic.json`. Merged with user overrides (user value replaces reference value per nutrient). A `null` value for a nutrient means no UL is established; that nutrient is exempt from UL validation.

  

- **Micronutrient RDI Reference:** Daily RDI targets per micronutrient, as defined by `U.micronutrient_targets`. The **full** prorated weekly goal line is `daily_RDI × D` (prorated to the planning horizon `D`). The **hard weekly minimum** used for acceptance, feasibility (FC-4), and FM-4 diagnostics applies to must-meet micronutrients only and is **τ × daily_RDI × D** with τ = `U.micronutrient_weekly_min_fraction` (default 1.0). Daily RDIs are based on maintenance calories (not deficit calories). (Source: nutrition-knowledge.md)

  

- **Scalable Carb Source Lists (conditional):** When `enable_primary_carb_downscaling` is `true`, two reference lists — rice variants and potato variants — define which ingredient names are eligible for carb scaling (see Section 2.2, Ingredient Classification for Carb Scaling). These lists are stored in `data/reference/scalable_carb_sources.json` alongside the existing UL demographic data (`data/reference/ul_by_demographic.json`). The file shall contain two keyed arrays (one for rice variants, one for potato variants). Maintenance of these lists is a data concern, not an algorithm concern — the algorithm loads them once at initialization and treats them as immutable for the duration of the search.

- **Canonical Recipe Tags:** Slot-level tag decisions shall consume canonical per-recipe tags from `recipe_tags.json` / `tags_by_id`, hydrated into `PlanningRecipe.canonical_tag_slugs` and, for hard constraints, `PlanningRecipe.hard_eligible_tag_slugs`. `Recipe.tags` is a compatibility projection only and shall not be used for hard filtering or planner decisioning. Hard-eligible tags are: approved tags, or non-LLM user/system tags permitted by the tag semantics contract. LLM tags with lifecycle `proposed` or `rejected` are not hard-eligible.

  

### 2.4 Planning Horizon

  

- **D**: Number of days to plan, where 1 ≤ D ≤ 7.

- **Total slots**: The sum of meal slots across all D days. Let N = total number of decision points (slots) across the plan.

  

---

  

## 3. State Representation

  

At any point during the search, the algorithm state S is defined as:

  

### 3.1 Assignment Sequence

  

**`assignments`**: An ordered list of tuples `(day, slot_index, recipe_id)` representing all recipe-to-slot assignments made so far. The length of this list equals the number of decisions made. The ordering corresponds exactly to the decision order defined in Section 6.1.

  

### 3.2 Daily Trackers

  

For each day d (1 ≤ d ≤ D) that has at least one assignment, a daily tracker `T_d` contains:

  

| Field | Type | Description |

|---|---|---|

| `calories_consumed` | float | Sum of calories from all recipes assigned to day d so far |

| `protein_consumed` | float | Sum of protein (g) |

| `fat_consumed` | float | Sum of fat (g) |

| `carbs_consumed` | float | Sum of carbs (g) |

| `micronutrients_consumed` | Dict[str, float] | Sum of each micronutrient from all recipes assigned to day d so far. This dictionary includes **all** micronutrients that appear in recipe nutrition profiles — not only those in `U.micronutrient_targets` ("tracked" micronutrients), but also any micronutrient that has a resolved UL. This broader scope is required because UL enforcement (HC-4, FC-3) is independent of `micronutrient_targets` (see Section 4, HC-4). |

| `used_recipe_ids` | Set[str] | Set of recipe IDs assigned to day d so far |

| `non_workout_recipe_ids` | Set[str] | Subset of `used_recipe_ids`: only recipes assigned to slots where `is_workout_slot = false`. Used to enforce HC-8. |

| `slots_assigned` | int | Number of slots assigned for day d |

| `slots_total` | int | Total number of slots for day d |

  

### 3.3 Weekly Tracker

  

A single weekly tracker `W` contains:

  

| Field | Type | Description |

|---|---|---|

| `weekly_totals` | NutritionProfile | Aggregate nutrition across all fully completed days plus the current partial day |

| `days_completed` | int | Number of days that have been fully planned and validated |

| `days_remaining` | int | D − `days_completed` |

| `carryover_needs` | Dict[str, float] | For each tracked micronutrient: the accumulated deficit that must be compensated by remaining days. **τ-aware:** after `days_completed = k`, computed as `max(0, τ × daily_RDI × k − weekly_totals[nutrient])` where τ = `U.micronutrient_weekly_min_fraction`. When τ = 1.0 this reduces to the legacy `max(0, (daily_RDI × k) − weekly_totals[nutrient])`. |

  

### 3.4 Adjusted Daily Micronutrient Targets

  

At the start of each day d, the per-day micronutrient targets are adjusted to account for accumulated deficits:

  

For each tracked micronutrient `n` (i.e., `n ∈ U.micronutrient_targets`):

- `base_daily_target(n) = U.micronutrient_targets[n]`

- `adjusted_daily_target(n) = base_daily_target(n) + (carryover_needs(n) / days_remaining)`

  

Where `days_remaining` includes the current day. **`carryover_needs` is τ-aware** (Section 3.3); adjusted daily targets inherit that policy without duplicating the τ formula here.

  

(Source: reasoning-logic.md, Initialization Phase)

  

### 3.5 Initial State

  

The initial state S₀ is constructed as follows:

  

1. Meal-prep `batch_locks` are sorted deterministically and normalized into effective pinned assignments. If a batch lock and an explicit pin target the same canonical `SlotAddress`, the batch lock wins. If two batch locks target the same `SlotAddress` with incompatible recipes, the algorithm shall fail before search with `FM-BATCH-CONFLICT` (Section 11).

2. `assignments` is initialized with all effective pinned assignments (HC-6), including batch locks after normalization. Pinned assignments are inserted at their corresponding positions in the decision order.

3. Daily trackers for days with pinned assignments are initialized with the nutrition from those pinned recipes. `non_workout_recipe_ids` is populated based on whether each pinned slot's `is_workout_slot` is false.

4. Weekly tracker is initialized at zero, then updated with nutrition from pinned recipes.

5. All non-pinned decision points are unassigned.

  

**Pinned assignment pre-validation:** Before the search begins, all pinned assignments shall be validated against hard constraints. If any pinned recipe violates HC-1 (excluded ingredient), HC-2 (two pinned assignments on the same day use the same recipe ID), HC-3 (cooking time), HC-5 (would single-handedly exceed calorie ceiling), or HC-8 (consecutive-day non-workout repetition with another pinned assignment; batch-locked slots are not checked, see HC-8), the algorithm shall reject immediately with failure mode FM-3 (Section 11) without entering the search. If every slot of a day is pinned (or locked into an effective pin) and that day's totals fail daily validation (Section 6.5), the algorithm shall likewise reject immediately with FM-3 without entering the search.

**Precedence:** Slot resolution is deterministic and shall follow this order: batch lock > explicit pin > required tags > preferred tags/scoring. Required tags participate only in non-pinned candidate generation. Preferred tags are soft-only and may influence scoring or tie-breaking but shall not reject a candidate.

  

### 3.6 Per-Meal Target Distribution

  

At each decision point `(d, s)`, the algorithm computes a **per-meal target** that represents the ideal nutritional contribution of the recipe to be assigned. This target is derived by distributing the day's remaining nutritional budget across the remaining unassigned slots for that day:

  

- `remaining_calories = daily_calories − T_d.calories_consumed`

- `remaining_protein = daily_protein_g − T_d.protein_consumed`

- `remaining_fat_max = daily_fat_g.max − T_d.fat_consumed`

- `remaining_carbs = daily_carbs_g − T_d.carbs_consumed`

- `slots_left = T_d.slots_total − T_d.slots_assigned` (including the current slot)

  

Base per-meal target = remaining / slots_left, with the following adjustments for activity context:

  

| Context | Adjustment |

|---|---|

| `pre_workout` | Protein reduced (factor < 1.0); carbs increased (factor > 1.0); prefer low fiber, low fat macro profile |

| `post_workout` | Protein increased (factor > 1.0); carbs increased (factor > 1.0) |

| `high satiety` | Calories increased; protein increased; fat increased |

| default | Even distribution |

  

(Source: reasoning-logic.md, Rule 2 and Step 3)

  

The exact multiplicative factors (e.g., 0.8× protein for pre-workout, 1.2× for post-workout) are defined by the current implementation and are considered normative. The specification requires these adjustments to exist with the relative ordering shown above.

  

---

  

## 4. Hard Constraints

  

A hard constraint violation renders the assignment (or plan) **invalid**. The algorithm shall never produce output that violates a hard constraint.

  

### HC-1: Ingredient Exclusion



No recipe assigned to any slot shall contain an ingredient matching any entry in `U.excluded_ingredients`. Matching is performed on normalized ingredient names (case-insensitive, trimmed) **after** allergy class expansion at the profile boundary.



**Safety guarantee (allergies):** HC-1 is a safety guarantee for allergies. Allergy terms are expanded once into the allergen class's member ingredient names (plus the term itself) using `data/reference/allergen_classes.json`. Disliked foods stay exact-name exclusions and are not class-expanded. An ingredient missing from the class table is a coverage hole: committed data and the LLM recipe validator require classification; plan responses warn when allergies are present and the pool contains unclassified ingredients.



This constraint encompasses both allergens and strongly disliked foods as absolute prohibitions in the expanded `excluded_ingredients` list. Substring matching is not used (e.g. `egg` must not exclude `eggplant`; dislike `butter` must not exclude `peanut butter`).

  

### HC-2: Recipe Uniqueness Per Day

  

For any single day d, no recipe ID shall appear more than once across all meal slots of day d.

  

(Source: planner-rules.md — "A recipe may not appear more than once in a single day")

  

### HC-3: Cooking Time

  

For each meal slot with derived `cooking_time_max` (from busyness level), the assigned recipe's `cooking_time_minutes` shall not exceed `cooking_time_max`.

  

Busyness level 4 has no upper bound; any cooking time is permitted.

  

(Source: reasoning-logic.md, Rule 3)

  

### HC-4: Daily Upper Tolerable Intake (UL)

  

For each completed day d, and for each micronutrient with a non-null resolved UL:

  

`T_d.micronutrients_consumed[nutrient] ≤ resolved_UL[nutrient]`

  

Intake exactly equal to the UL is valid. Only strict excess (>) constitutes a violation.

  

ULs are **daily** limits. They are enforced independently for each day. Weekly averaging shall not weaken daily UL enforcement.

  

UL enforcement is independent of `U.micronutrient_targets`. A nutrient may have a UL (from demographic reference data) even if the user has not set an RDI target for it. The daily total for that nutrient is still computed and checked against the UL.

  

(Source: planner-rules.md, reasoning-logic.md, next-steps.md — "ULs are DAILY limits — enforced per-day, never averaged")

  

### HC-5: Calorie Deficit Mode

  

If `U.max_daily_calories` is set (non-null), then for every day d:

  

`T_d.calories_consumed ≤ U.max_daily_calories`

  

Any day exceeding this ceiling is invalid.

  

(Source: nutrition-knowledge.md, reasoning-logic.md, DESIGN_UNDERSTANDING.md)

  

### HC-6: Pinned Meal Assignments

  

If `U.pinned_assignments` contains an entry `(d, s) → recipe_id`, then:

  

1. Slot `(d, s)` shall be assigned exactly `recipe_id`. No alternative recipe may be assigned.

2. The algorithm shall not modify or remove a pinned assignment during backtracking.

3. Backtracking shall skip over pinned slots (Section 9.2).

  

Pinned assignments are validated before the search begins (Section 3.5). A pinned recipe that violates HC-1, HC-2, HC-3, HC-5, or HC-8 is an immediate failure (FM-3). A fully pinned day that fails daily validation is also an immediate failure (FM-3).

  

(Source: next-steps.md, Step 3d — "The algorithm cannot ignore this")

**Batch lock precedence:** Meal-prep batch locks are planner-facing pins addressed by canonical `SlotAddress = (day_index, slot_index)`. Batch locks shall be merged into the effective pinned assignment map before search and shall override explicit user pins for the same slot. A locked slot is assigned directly and is not subject to free candidate generation or scoring. If a locked recipe does not satisfy the slot's required tags, the lock still wins; the result may include a warning, but required tags do not override a batch lock.

  

### HC-7: Preference Shall Not Override Feasibility

  

Preference scoring (liked foods, taste matching) shall not cause the selection of a recipe that renders the plan nutritionally infeasible. Specifically: if selecting a higher-preference recipe would prevent any subsequent combination of recipes from meeting daily or weekly nutritional targets, and a lower-preference recipe would not, the lower-preference recipe shall be preferred.

  

This constraint is enforced structurally by the search strategy: hard constraints and feasibility checks (Section 5) take precedence over scoring (Section 8).

  

(Source: planner-rules.md — "Preference scoring MUST NOT override nutrition feasibility")

  

### HC-8: Consecutive-Day Non-Workout Repetition

  

For two consecutive days d and d+1 in the planning horizon: if recipe r is assigned to a slot on day d where `is_workout_slot = false`, then recipe r shall not be assigned to any slot on day d+1 where `is_workout_slot = false`.

  

Formally: for all d ∈ {1, ..., D−1}, if `r ∈ T_d.non_workout_recipe_ids`, then r shall not appear in `T_{d+1}.non_workout_recipe_ids`.

  

**Exemptions:** Recipes assigned to workout slots (`is_workout_slot = true`, i.e., slots whose `activity_context` includes `pre_workout` or `post_workout`) are exempt. The exemption applies per-assignment, not per-recipe:

- A recipe assigned to a workout slot on day d does not restrict that recipe on day d+1 in any slot type.

- A recipe assigned to a non-workout slot on day d is restricted on day d+1 only for non-workout slots — it may still appear in a workout slot on day d+1.

**Batch-locked slots:** A slot held by a meal-prep batch lock (Section 3.5) is not checked against day d−1, so one batch may fill the same meal on consecutive days. Its recipe still counts in `T_d.non_workout_recipe_ids` when the slot is non-workout, so the planner and explicit pins cannot add that recipe to other non-workout slots on day d+1.

  

**Non-consecutive repetition is permitted:** A recipe in a non-workout slot on day d may appear in a non-workout slot on day d+2 or later.

  

**Day 1 special case:** On the first day (d = 1), there is no prior day, so HC-8 imposes no restrictions.

  

**Rationale:** Prevents monotonous plans where the same non-workout meals repeat daily, while allowing workout-timed meals (pre/post-workout) to repeat freely since these recipes are often selected for specific macro profiles (e.g., high-carb pre-workout) where variety is less important than function.

### HC-9: Slot-Level Required Tags

For any non-pinned slot with `required_tag_slugs`, a candidate recipe r shall satisfy all required slugs for that slot. Matching is performed against `r.hard_eligible_tag_slugs` when present; otherwise it falls back to `r.canonical_tag_slugs` only for inputs that do not provide lifecycle metadata.

Required-tag checks shall use only planner-eligible tags. LLM-generated tags in lifecycle state `proposed` or `rejected` are excluded from hard decisioning even when their slug appears in the canonical recipe tag payload. `Recipe.tags` shall not be used for this check.

`preferred_tag_slugs` are not part of HC-9. Missing preferred tags shall never reject a candidate solely for preference mismatch.

  

---

  

## 5. Feasibility (Forward-Looking) Constraints

  

Feasibility constraints are evaluated when a candidate recipe r is tentatively considered for assignment at decision point `(d, s)`. They determine whether the remaining unassigned slots — given the tentative assignment — can still yield a valid plan. If any feasibility constraint fails, candidate r is pruned (not assigned).

  

Feasibility checks are **conservative**: they may permit candidates that ultimately lead to infeasible plans (detected later and resolved by backtracking), but they shall not prune candidates that could lead to valid plans.

  

### FC-1: Daily Calorie Feasibility

  

After tentatively assigning r to `(d, s)`:

  

- Let `C_used = T_d.calories_consumed + r.nutrition.calories`

- Let `C_remaining = daily_calories_target − C_used`

- Let `k = slots_remaining_today` (non-pinned, unassigned slots after s on day d)

  

If `U.max_daily_calories` is set and `C_used > U.max_daily_calories`: **reject** (violates HC-5).

  

If `k > 0`: verify that `C_remaining` can be plausibly distributed among k slots. The check uses the ±10% daily calorie tolerance defined in Section 6.5: if the minimum achievable calories from k remaining eligible recipes would still leave the day's total within `daily_calories ± 10%`, the check passes. If the day is already beyond the +10% overage with no slots to compensate (`C_remaining < -0.10 × daily_calories` and `k = 0`), the check fails.

  

### FC-2: Daily Macro Feasibility

  

After tentatively assigning r, verify for each macronutrient (protein, fat, carbs) that the remaining gap can be plausibly filled by the remaining slots. The check is analogous to FC-1 applied per-macro:

  

- For protein and carbs: the remaining target minus consumed-so-far must be achievable by the remaining slots, within the ±10% tolerance.

- For fat: the remaining fat consumed must be capable of staying within `[fat_min, fat_max]` given the remaining slots.

  

### FC-3: Daily UL Feasibility (Incremental)

  

After tentatively assigning r, for each micronutrient with a non-null UL:

  

`T_d.micronutrients_consumed[nutrient] + r.nutrition.micronutrients[nutrient] ≤ resolved_UL[nutrient]`

  

If any UL is strictly exceeded by the tentative running total, **reject** r. (This is an incremental application of HC-4.)

  

### FC-4: Weekly Micronutrient Feasibility



Evaluated at the start of each day d (d > 1), before assigning any slot for that day:



For each must-meet micronutrient n (i.e., `n ∈ U.micronutrient_must_meet`):

- Let `weekly_minimum_required(n) = τ × daily_RDI(n) × D` where τ = `U.micronutrient_weekly_min_fraction`

- Let `consumed(n) = W.weekly_totals[n]` (totals from completed days only)

- Let `max_remaining(n) = Σ_{d' = d}^{D} max_daily_achievable(n, d')` (including the current day)



If `consumed(n) + max_remaining(n) < weekly_minimum_required(n)` for any must-meet nutrient n: the deficit is **irrecoverable**. Trigger backtracking to the previous day (Section 9).



**Precomputation of `max_daily_achievable(n, d)`:** Because the recipe pool R and schedule are static for the duration of the search, per-day maxima shall be precomputed once before the search begins. For day d, `max_daily_achievable(n, d)` is the maximum amount of nutrient n provided by any **valid day assignment** for day d: a combination of distinct eligible recipes (HC-2), one per slot, that passes daily calorie/macro/ceiling/UL validation (Section 6.5) under the day's pins and slot filters. The implementation builds this table by enumerating each day's valid combinations (reusing the same enumeration used for post-search failure attribution).



**Fallback (loose top-M bound):** When primary-carb downscaling is enabled, when day enumeration hits its node or solution cap, or when no micronutrients are must-meet, the planner shall fall back to the legacy estimate: for a day with M slots, the sum of the M highest values of nutrient n across distinct recipes in R (ignoring calorie/macro/eligibility). Under the fallback, per-slot prefix pruning (below) is disabled.



**Per-slot bound check (tight mode only):** When the tight per-day table is available and D > 1 with must-meet micronutrients, each candidate recipe r at decision `(d, s)` is rejected if, for any must-meet n,



`consumed(n) + max_prefix(n, d, prefix∥r) + Σ_{d' = d+1}^{D} max_daily_achievable(n, d') < weekly_minimum_required(n)`,



where `prefix` is the recipe sequence already assigned on day d for slots before s, and `max_prefix(n, d, ·)` is the maximum nutrient n over valid day-d completions that start with that prefix (missing prefix ⇒ no valid completion ⇒ reject). Candidates that pass keep the planner's usual score order; the bound never overestimates, so it cannot rule out a feasible plan.



A horizon-level structural check before search uses the same per-day maxima: if `Σ_d max_daily_achievable(n, d) < weekly_minimum_required(n)` for any must-meet n, fail with FM-4 without searching.

  

### FC-5: Recipe Pool Sufficiency

  

At each decision point `(d, s)`, after filtering the recipe pool by hard constraints (HC-1, HC-2, HC-3, HC-6, HC-8, HC-9) and removing recipes already used on day d (HC-2):

  

If the resulting candidate set is **empty**, the current partial assignment is infeasible. Trigger backtracking (Section 9).

  

Additionally, for each remaining unassigned slot `(d, s')` where `s' > s` on day d: verify that at least one eligible recipe exists (accounting for recipes that will be marked as used by earlier slots). If any future slot on the same day has zero eligible candidates under the most optimistic assumptions, trigger backtracking.

  

---

  

## 6. Search Strategy

  

### 6.1 Decision Ordering

  

Decisions are made in a fixed, deterministic total order:

  

1. Days are processed sequentially: d = 1, 2, ..., D.

2. Within each day, meal slots are processed in chronological order (by `time`).

3. The decision sequence is: `(1, 1), (1, 2), ..., (1, M₁), (2, 1), ..., (D, M_D)` where `M_d` is the number of meal slots on day d.

  

This defines a total of N = Σ M_d decision points.

  

### 6.2 Handling of Pinned Slots

  

At each decision point `(d, s)`:

- If `(d, s)` has a batch lock after normalization: accept the locked recipe immediately. No scoring is performed. No alternatives are considered. Update state and advance.

- Else if `(d, s)` has a pinned assignment (HC-6): accept the pinned recipe immediately. No scoring is performed. No alternatives are considered. Update state and advance.

- Otherwise: proceed with candidate generation and scoring.

  

### 6.3 Candidate Generation

  

At each non-pinned decision point `(d, s)`:

  

1. Start with the full recipe pool R.

2. If the slot has `required_tag_slugs`, **remove** recipes that do not satisfy all required slugs using the hard-eligible planner tag set (HC-9). This check uses `PlanningRecipe.hard_eligible_tag_slugs` when available and excludes proposed/rejected LLM tags. It does not use `Recipe.tags`.

3. **Remove** recipes that violate HC-1 (excluded ingredients).

4. **Remove** recipes already assigned to day d (HC-2).

5. **Remove** recipes whose `cooking_time_minutes` exceeds the slot's `cooking_time_max` (HC-3).

6. **Remove** recipes that would cause the day's calories to exceed `max_daily_calories` if set (HC-5).

7. If `is_workout_slot = false` for slot s AND d > 1: **Remove** recipes that appear in `T_{d-1}.non_workout_recipe_ids` (HC-8).

8. **Remove** recipes that fail feasibility checks FC-1 through FC-3.

9. **Primary Carb Downscaling augmentation (conditional):** If `U.enable_primary_carb_downscaling = true` AND `sedentary ∈ activity_context` for slot s AND slot s is not a pinned assignment: collect all recipes from R that were removed in step 6 (HC-5 calorie ceiling) or step 8 (FC-1 calorie overflow) **specifically due to calorie excess** and that possess a primary carb source (Section 2.2). Apply the Primary Carb Downscaling operator (Section 6.7) to generate scaled variants of those recipes. Each variant that passes all hard constraints and feasibility checks (evaluated identically to steps 2–8) is added to the candidate pool. If this feature is inactive, this step is skipped.

10. The remaining set — original surviving candidates from step 8 plus any valid scaled variants from step 9 — is the **candidate set** `C(d, s)`.

  

If `C(d, s)` is empty, trigger backtracking (Section 9, BT-1).

If the slot had `required_tag_slugs`, the recipe pool before the required-tag filter was non-empty, and the required-tag filter leaves zero candidates, the terminal failure report shall use `FM-TAG-EMPTY` with `day_index`, `slot_index`, and `required_tag_slugs` (Section 11).

  

### 6.4 Greedy Selection

  

All candidates in `C(d, s)` are scored using the cost function (Section 8). Candidates are sorted by score descending (highest first), with ties broken as defined in Section 7. The algorithm selects the first (highest-scoring) candidate.

  

### 6.5 Day Completion Validation

  

When all slots for a day d have been assigned, perform **daily validation**:

  

**Macro Validation:**

- Calories: `|T_d.calories_consumed − daily_calories| ≤ 0.10 × daily_calories` (±10% tolerance)

- Protein: `|T_d.protein_consumed − daily_protein_g| ≤ 0.10 × daily_protein_g` (±10% tolerance)

- Carbs: `|T_d.carbs_consumed − daily_carbs_g| ≤ 0.10 × daily_carbs_g` (±10% tolerance)

- Fat: `daily_fat_g.min ≤ T_d.fat_consumed ≤ daily_fat_g.max`

  

**UL Validation:**

- For each micronutrient with non-null UL: verify HC-4.

  

**Calorie Ceiling Validation:**

- If `max_daily_calories` is set: verify HC-5.

  

If any validation check fails, trigger backtracking (Section 9, BT-2).

  

If all checks pass:

- Increment `W.days_completed`.

- Add day d's nutrition totals to `W.weekly_totals`.

- Recompute `W.carryover_needs` for all tracked micronutrients.

- Proceed to day d+1.

  

### 6.6 Plan Completion Validation (Weekly)

  

When all D days have been fully assigned and individually validated, perform **weekly validation**:

  

For each must-meet micronutrient n (i.e., `n ∈ U.micronutrient_must_meet`):

- `W.weekly_totals[n] ≥ τ × daily_RDI(n) × D` where τ = `U.micronutrient_weekly_min_fraction`

  

The **full** prorated user goal line remains `daily_RDI × D`; the **minimum** enforced here is the τ fraction of that total. The horizon is **prorated**: if D = 3, the full goal line is `daily_RDI × 3`, not the full 7-day RDI. When τ = 1.0, the minimum equals the full prorated line.

  

(Source: planner-rules.md — strict default τ = 1.0; relaxed τ < 1.0 is a documented product option with transparency requirements; UL rules are unchanged. nutrition-knowledge.md remains the rationale for maintenance-calorie-based RDIs.)

  

**Reporting:** When the plan **passes** weekly validation but, for any tracked `n`, `W.weekly_totals[n] < daily_RDI(n) × D`, the result shall include a **soft deficit** warning (`micronutrient_soft_deficit`) listing `n`, the achieved total, `full_req = daily_RDI × D`, `must_meet`, and `min_req`. `min_req` is `τ × daily_RDI × D` for a must-meet nutrient (listed only when τ < 1.0) and 0 for a soft one.



**Sodium is a limit, not a goal to reach.** Unless it is must-meet, sodium below its target is not a soft deficit, does not steer scoring or tie-breaks, and is left out of coverage (Section 6.8). Only the sodium advisory below applies to it.

  

**Sodium advisory:** If the planned total for Sodium exceeds 200% of **`daily_RDI(Sodium) × D`** — i.e. 200% of the user’s **stated sodium RDI** summed over the horizon **without** applying τ — this should be flagged as a warning in the output. It is not a hard constraint and does not trigger backtracking. (Source: reasoning-logic.md, planner-rules.md)

  

If weekly validation fails, trigger backtracking (Section 9, BT-3).

  

If weekly validation passes, the algorithm runs the coverage pass (Section 6.8) and terminates successfully (Section 10, TC-1).

  

### 6.7 Primary Carb Downscaling (Optional Feature)

  

**Placement justification:** This section is placed within the Search Strategy (Section 6) because the operator modifies candidate generation behavior (Section 6.3, step 9). It is not a hard constraint, feasibility check, scoring component, or backtracking rule — it is a bounded search augmentation that generates additional candidates from recipes that would otherwise be discarded due to calorie excess.

  

**Activation:** This feature is active only when `U.enable_primary_carb_downscaling = true`. When inactive (`false` or unset), the entirety of this section has no effect on the algorithm.

  

#### 6.7.1 Purpose

  

The Primary Carb Downscaling operator generates reduced-carb **scaled variants** of candidate recipes that would otherwise be rejected due to calorie excess (HC-5 or FC-1). Its purpose is to reduce unnecessary backtracking by fitting a nutritionally suitable recipe into the day's remaining calorie budget through a bounded reduction of its primary carb source quantity.

  

The operator is conservative: it modifies only a single ingredient in a controlled, bounded manner, and all variants must independently satisfy every hard constraint before being admitted as candidates.

  

#### 6.7.2 Preconditions

  

The operator shall be applied to a recipe r at decision point `(d, s)` only when **all** of the following conditions are met:

  

1. `U.enable_primary_carb_downscaling = true`.

2. The slot's `activity_context` contains `sedentary`. If the slot's `activity_context` contains `pre_workout` or `post_workout`, the operator shall not apply, regardless of other flags present.

3. Recipe r was rejected during candidate generation (Section 6.3) **specifically due to calorie excess**: either an HC-5 violation (assigning r would exceed `max_daily_calories`) or an FC-1 calorie overflow failure.

4. Recipe r possesses a **primary carb source** as defined in Section 2.2: a scalable carb source ingredient (rice variant or potato variant) that is the single highest carbohydrate contributor in the recipe, is not `is_to_taste`, and has a non-zero quantity.

5. The slot `(d, s)` is **not** a pinned assignment. Pinned assignments (HC-6) are fixed and shall not be modified in any form.

  

If any precondition is not met, the operator does not apply to that recipe at that decision point. The recipe remains rejected and no variants are generated.

  

#### 6.7.3 Scaling Mechanics

  

For a recipe r with primary carb source ingredient at original quantity `q_original`, the operator generates up to **K** scaled variants, where:

  

- **K** = `U.max_scaling_steps` (configurable, default: 4)

- **σ** = `U.scaling_step_fraction` (configurable, default: 0.10)

  

Variant i (for i = 1, 2, ..., K) sets the primary carb source quantity to:

  

`q_i = q_original × (1 − i × σ)`

  

**Lower bound constraint:** Every variant shall satisfy `q_i > 0`. The configuration shall satisfy `K × σ < 1.0`. If this invariant is violated, the effective K is reduced to the largest integer k such that `k × σ < 1.0`. Any step i where `q_i ≤ 0` shall not be generated.

  

With default parameters (K = 4, σ = 0.10), the variants are:

  

| Variant | Quantity | Fraction of Original |

|---|---|---|

| 1 | `q_original × 0.90` | 90% |

| 2 | `q_original × 0.80` | 80% |

| 3 | `q_original × 0.70` | 70% |

| 4 | `q_original × 0.60` | 60% |

  

**Only the primary carb source ingredient is modified.** All other ingredients in the recipe retain their original quantities. The recipe's cooking time, instructions, and all non-nutritional attributes are unchanged.

  

#### 6.7.4 Nutrition Recalculation

  

After scaling, each variant's total nutrition profile shall be recomputed to reflect the modified primary carb source quantity:

  

- Let `contribution_original` = the full nutritional contribution (calories, protein, fat, carbs, and all micronutrients) of the primary carb source ingredient at quantity `q_original`.

- Let `contribution_scaled` = the nutritional contribution at quantity `q_i`, computed proportionally: `contribution_scaled = contribution_original × (q_i / q_original)`.

- Variant total nutrition = `r.nutrition − contribution_original + contribution_scaled`.

  

This recalculation applies to **all** nutritional fields: calories, protein, fat, carbs, and every micronutrient contributed by the primary carb source ingredient. The nutritional contributions of all other ingredients are unchanged.

  

The per-ingredient nutritional contribution of the primary carb source is available via the precomputed `primary_carb_contribution` field on the recipe (see Section 2.2). Specifically: `contribution_original = r.primary_carb_contribution`.

  

#### 6.7.5 Variant Evaluation

  

Each generated variant is evaluated against all hard constraints and feasibility checks, identically to any standard candidate recipe:

  

- **HC-1, HC-2, HC-3, HC-6, HC-7, HC-8, HC-9:** Unaffected by quantity scaling (the ingredient list, recipe identity, cooking time, tag payload, and assignment constraints are unchanged).

- **HC-4 (Daily UL):** Rechecked with the variant's recalculated micronutrient totals. Scaling down a carb source is expected to reduce — not increase — micronutrient contributions, but this must be verified, not assumed.

- **HC-5 (Calorie Deficit Mode):** Rechecked with the variant's recalculated calories. This is the primary constraint the operator is designed to satisfy.

- **FC-1, FC-2, FC-3:** Rechecked with the variant's recalculated nutrition profile.

  

Only variants that pass **all** hard constraints and feasibility checks are added to the candidate set `C(d, s)`. Variants that still violate constraints are discarded.

  

#### 6.7.6 Variant Identity and Determinism

  

A scaled variant of recipe r is identified by the tuple `(r.id, i)` where `i` is the scaling step (1 through K). For the purposes of:

  

- **HC-2 (Recipe Uniqueness Per Day):** A scaled variant counts as the same recipe as the original. Assigning any variant `(r.id, i)` to a slot on day d prevents the original recipe r and all other variants of r from being assigned to another slot on day d.

- **HC-8 (Consecutive-Day Repetition):** A scaled variant inherits the original recipe's ID and is subject to the same consecutive-day constraints.

- **Scoring (Section 8):** Each variant is scored independently using its recalculated nutrition profile through the same cost function as all other candidates.

- **Heuristic ordering (Section 7):** Variants compete alongside all other candidates (including the unscaled original, if it is also in the candidate set) in the scoring and tie-breaking order. The algorithm may select any variant or the original based solely on score.

  

The operator is **deterministic**: given the same recipe, the same configuration parameters, and the same state, the same set of variants is generated in the same order.

  

#### 6.7.7 Interaction with Backtracking

  

The operator is evaluated during candidate generation (Section 6.3, step 9), which occurs **before** any backtracking trigger. If the operator produces valid variants that are added to `C(d, s)`, the candidate set is non-empty and backtracking (BT-1) is not triggered. The greedy selection (Section 6.4) then proceeds normally, potentially selecting a scaled variant and avoiding backtracking entirely.

  

If no variants pass evaluation (all remain in calorie excess or violate other constraints), the candidate set is unaffected. If `C(d, s)` is still empty, BT-1 triggers and standard backtracking rules (Section 9) apply.

  

The operator does not introduce additional backtracking triggers. It does not modify the backtracking procedure. It does not apply retroactively to meals already assigned to earlier slots — it operates only at the current decision point during forward candidate generation.

  

#### 6.7.8 Constraints on the Operator

  

1. **Reduction only:** The operator shall only reduce quantity, never increase. All variants satisfy `q_i < q_original`.

2. **Strictly positive quantity:** All variants satisfy `q_i > 0`. The primary carb source is never reduced to zero and never removed from the recipe.

3. **Single ingredient only:** Only the primary carb source ingredient is scaled per recipe. No other ingredients are modified.

4. **Eligible sources only:** Only ingredients classified as rice variants or potato variants (per the reference lists in Section 2.3) are eligible. No other carbohydrate sources (bread, pasta, oats, tortillas, etc.) shall be scaled.

5. **Sedentary slots only:** The operator shall not apply to any slot whose `activity_context` includes `pre_workout` or `post_workout`.

6. **Bounded steps:** At most K variants are generated per recipe per decision point. The operator shall not be applied iteratively to its own output — a variant is never itself an input to another round of scaling.

7. **Hard constraint compliance:** Scaled variants must independently satisfy all hard constraints (HC-1 through HC-9). The operator creates no exceptions.

8. **Pinned assignment immunity:** Pinned meals shall not be scaled. The operator applies only to non-pinned decision points.

  

---

  

### 6.8 Coverage Pass (Soft Micronutrient Goals)

  

Because a soft goal never rejects a plan, search can stop at a plan that leaves gaps another valid plan would close. When the plan passes Section 6.6 and at least one tracked micronutrient is soft, the planner improves it once before returning it.

  

**Coverage** is the mean, over all tracked micronutrients (must-meet ones included, sodium only when must-meet; Section 6.6), of `min(1, W.weekly_totals[n] / (daily_RDI(n) × D))`. τ does not apply.

  

**Procedure.** Repeat, at most `3 × D` times: among all replacements of one day's recipes by another valid combination for that day, take the one with the highest coverage. Stop when none raises coverage by at least 0.001. Ties keep the first in day order, then enumeration order. If a day has too many combinations to enumerate within the fixed node budget, only single-meal replacements are considered for it.

  

**A replacement shall not:**

- break any hard constraint, including HC-8 against both neighbouring days, daily validation (Section 6.5) and must-meet floors (Section 6.6);

- change a pinned or batch-locked slot;

- lower that day's number of meal-type matches or preferred-tag matches;

- lower the number of distinct recipes in the plan.

  

The pass is skipped when Primary Carb Downscaling is enabled, because it does not model scaled variants. It is a pure function of planner inputs with fixed iteration order.

  

---

  

## 7. Heuristic Ordering

  

At each non-pinned decision point `(d, s)`, candidates in `C(d, s)` are ordered by composite score (Section 8), from highest to lowest.

  

### 7.1 Tie-Breaking

  

If two or more candidates have identical composite scores, ties are broken by the following cascade (applied in order until the tie is resolved):

  

1. **Higher micronutrient gap-fill coverage:** Prefer the recipe that provides non-zero amounts of more currently-deficient micronutrients (those below `adjusted_daily_target`).

2. **Higher total deficit reduction:** Among recipes covering the same count of deficient nutrients, prefer the one whose summed contributions to deficient nutrients (as a fraction of their respective remaining gaps) is greater.

3. **Liked food presence:** Prefer the recipe that contains more ingredients matching entries in `U.liked_foods`.

4. **Preferred tag matches:** Prefer the recipe with more matches against the current slot's `preferred_tag_slugs` and other soft tag-derived scoring hints. This rule is soft only and applies after hard candidate eligibility has already been determined.

5. **Lexicographic recipe ID:** As a final deterministic tie-breaker, prefer the recipe with the lexicographically smaller `id`.

  

Rule 5 ensures determinism: no two recipes share the same ID, so ties are always fully resolved.

  

---

  

## 8. Cost Function Definition

  

The cost function assigns a **score** to each candidate recipe r at decision point `(d, s)` in state S. **Higher scores are better.** The algorithm selects the candidate with the highest score.

  

### 8.1 Composite Score

  

`Score(r, d, s, S) = w₁·NutritionMatch + w₂·MicronutrientMatch + w₃·SatietyMatch + w₄·Balance + w₅·ScheduleMatch + PreferredTagBonus + MealTypeBonus`

  

Each weighted component is normalized to the range [0, 100]. `PreferredTagBonus` is a bounded additive soft bonus derived from slot `preferred_tag_slugs` and tag-derived scoring hints; it is never used as a hard eligibility check. `MealTypeBonus` is a bounded additive soft bonus when the recipe's canonical tags include the slot's `meal_type` meal-role slug (`breakfast`, `lunch`, `dinner`, `snack`); it is never used as a hard eligibility check. There is no lunch/dinner equivalence in code — a recipe that fits both meals carries both tags.

  

### 8.2 Component Weights

  

The weights are derived from reasoning-logic.md (Step 4) with the following adjustments: Schedule Match is reduced from 20 to 10 points (since HC-3 already filters over-time recipes, reducing the discriminative value of this component), and the freed 10 points are redistributed equally to Satiety Match and Balance. The total remains 110:

  

| Component | Points | Normalized Weight |

|---|---|---|

| Nutrition Match | 40 | 40/110 ≈ 0.364 |

| Micronutrient Match | 30 | 30/110 ≈ 0.273 |

| Satiety Match | 15 | 15/110 ≈ 0.136 |

| Balance | 15 | 15/110 ≈ 0.136 |

| Schedule Match | 10 | 10/110 ≈ 0.091 |

  

The normalized weights sum to 1.0. The maximum achievable composite score is 100.

  

**Note:** These weights may be revised after empirical testing with real recipe pools and user profiles. The structural framework (weighted composite of normalized components) remains stable; only the numeric weights are subject to tuning.

  

**Note on Preference scoring:** Liked-food preference is addressed through tie-breaking (Section 7.1). Disliked foods are handled by hard exclusion in candidate generation (HC-1). Slot-level preferred tags and slot `meal_type` are soft-only; they may add a bounded score bonus (`PreferredTagBonus`, `MealTypeBonus`) or participate in tie-breaking, but they shall never remove a candidate from `C(d, s)`.

  

### 8.3 Nutrition Match (w₁ = 40/110)

  

Evaluates how well r's macronutrient profile matches the per-meal targets for slot `(d, s)` (Section 3.6).

  

**Sub-scores** (each 0–100, combined by equal-weight average unless otherwise specified):

  

- **Calories sub-score:** Let `deviation = |r.nutrition.calories − meal_calorie_target| / meal_calorie_target`. Score = `max(0, 100 × (1 − deviation / 0.10))`. Deviation ≤ 10% yields score ≥ 0; deviation = 0 yields 100.

  

- **Protein sub-score:** Same formula as calories, using protein values. The meal protein target is adjusted for activity context:

- `pre_workout`: target reduced (favor lower protein to maximize carb absorption)

- `post_workout`: target increased (favor higher protein for synthesis)

- (Source: reasoning-logic.md, Rule 2)

  

- **Fat sub-score:** Evaluates whether r's fat contribution keeps the day's running fat total on track to land within `[fat_min, fat_max]`. Score is highest when the running total plus r's fat, divided proportionally, projects toward the midpoint of the range.

  

- **Carbs sub-score:** Same deviation formula as calories, using carb values. Adjusted for timing context:

- `pre_workout`: adequate carb amount with low-fiber, low-fat, medium-low-protein profile is favored

- `post_workout`: good carb amount for recovery

- `sedentary`: lower carbs preferred, but shall not dominate over hitting the daily carb target

- `overnight_fast_ahead`: complex carbs preferred for satiety

- (Source: reasoning-logic.md, Rule 2)

  

### 8.4 Micronutrient Match (w₂ = 30/110)

  

Evaluates how well r addresses outstanding micronutrient gaps.

  

**Inputs from state S:**

- `nutrients_still_needed`: set of tracked micronutrients where `T_d.micronutrients_consumed[n] < adjusted_daily_target(n)`, each with its remaining gap

- `carryover_needs`: tracked micronutrients with accumulated deficit from `W.carryover_needs`

- `nutrients_already_covered`: tracked micronutrients at or above `adjusted_daily_target`

  

**Scoring logic:**

- For each tracked micronutrient n provided by recipe r:

- If n ∈ `nutrients_still_needed`: contribution is scored proportionally to the fraction of the remaining gap that r fills. Nutrients with larger gaps (relative to target) receive higher weight.

- If n ∈ `carryover_needs`: additional bonus proportional to the weekly deficit for n.

- If n ∈ `nutrients_already_covered`: no contribution (score = 0 for this nutrient).

  

The component score is the weighted sum of per-nutrient contributions, normalized to [0, 100].

  

**Priority nutrients** (those with the greatest combined daily and weekly deficits) contribute disproportionately to the score. (Source: reasoning-logic.md, Rule 1 — "PRIORITIZE nutrients that are most below daily target, needed for weekly carryover, not already covered")

  

### 8.5 Satiety Match (w₃ = 15/110)

  

Evaluates how well r matches the satiety requirement for slot `(d, s)`.

  

**If `satiety_requirement = high`:**

- Higher fiber content → higher score

- Higher protein content → higher score

- Lower calorie density (calories per gram) → higher score

- Higher total calories → higher score (bigger meal for longer fasts)

- (Source: reasoning-logic.md, Rule 4 — "meal should be BIGGER with more calories")

  

**If `satiety_requirement = moderate`:**

- Moderate, balanced macros → higher score

- Avoids excessive satiety in a single meal → higher score

  

### 8.6 Balance (w₄ = 15/110)

  

Evaluates how well r complements the meals already assigned to day d.

  

**Sub-components:**

- **Nutrient diversity:** Avoids excessive duplication of micronutrients already well-covered by prior meals today. Recipes providing novel micronutrient contributions score higher.

- **Fat source diversity:** Penalizes over-reliance on the same fat sources (e.g., if prior meals are all beef/egg fat, prefer a recipe with different fat sources). (Source: nutrition-knowledge.md — "we really want to make sure we are getting a proper fat diversity")

- **Macro trajectory:** Evaluates whether the day's running macro totals are on track toward targets. Recipes that correct a macro imbalance score higher.

  

### 8.7 Schedule Match (w₅ = 10/110)

  

Evaluates the fit between r's cooking time and the slot's busyness level.

  

- `cooking_time_minutes ≤ cooking_time_max`: full score (100).

- For busyness level 4 (no upper bound): score based on proximity to a reasonable cooking time. Recipes closer to 30 minutes score higher than those requiring several hours.

  

**Note:** Recipes exceeding `cooking_time_max` for levels 1–3 are excluded during candidate generation (HC-3). This component differentiates recipes *within* the allowed range — a 5-minute recipe scores higher than a 14-minute recipe for a 15-minute slot. The weight (10/110) reflects the reduced discriminative value of this component given HC-3's filtering.

  

---

  

## 9. Backtracking Rules

  

### 9.1 Trigger Conditions

  

| Code | Condition | Triggered At |

|---|---|---|

| BT-1 | Empty candidate set `C(d, s) = ∅` | Decision point `(d, s)` during candidate generation |

| BT-2 | Daily validation failure for day d | Day d completion (Section 6.5) |

| BT-3 | Weekly validation failure: must-meet weekly totals below **τ × prorated minimum** (Section 6.6) | Plan completion (Section 6.6) |

| BT-4 | Weekly feasibility failure (FC-4) | Start of day d (d > 1) |

  

### 9.2 Backtracking Procedure

  

Backtracking follows **chronological backtracking** — the algorithm unwinds decisions in reverse decision order.

  

When backtracking is triggered:

  

**Step 1: Identify the backtrack target.**

- Starting from the current decision point, move backward through the decision order to find the most recent non-pinned decision point that has untried candidates. Call this `(d_b, s_b)`.

  

**Step 2: Unwind.**

- For every decision point between the current point and `(d_b, s_b)` (exclusive), in reverse order:

- If the decision point is non-pinned: remove its assignment from the state. Decrement the corresponding daily tracker (including `non_workout_recipe_ids` if applicable). Remove the recipe ID from `used_recipe_ids`. Decrement `slots_assigned`.

- If the decision point is pinned: **do not modify it**. The pinned assignment remains.

- At `(d_b, s_b)`: remove its current assignment from the state.

  

**Step 3: Advance the candidate pointer at `(d_b, s_b)`.**

- Move to the next candidate in the heuristic ordering (Section 7) that has not yet been tried at this decision point.

  

**Step 4: Re-enter forward search.**

- Assign the new candidate to `(d_b, s_b)`. Update the state. Proceed forward to `(d_b, s_b + 1)` (or the next day's first slot if `s_b` was the last slot of day `d_b`).

  

**Day boundary behavior:** If backtracking unwinds past the first slot of day d into day d−1, the daily tracker for day d is reset. The weekly tracker is updated to remove day d−1's contribution (since day d−1 is now being re-planned from the point of the backtrack target). All candidate lists for decision points on day d and beyond are invalidated and will be regenerated on the next forward pass — this is necessary because HC-8 exclusions for day d depend on day d−1's `non_workout_recipe_ids`, which may have changed.

  

### 9.3 Candidate List Persistence

  

At each decision point `(d, s)`, when the point is first visited during the current forward pass:

- The candidate set `C(d, s)` is generated and scored **once**.

- The sorted candidate list and a pointer (indicating which candidates have been tried) are stored.

- Upon backtracking to `(d, s)` without crossing a day boundary behind it, the pointer advances to the next untried candidate. The list is **not** regenerated or re-scored.

- If backtracking crossed a day boundary (i.e., assignments on a prior day changed), the candidate list for `(d, s)` is invalidated and regenerated on the next forward visit, since HC-8 exclusions may have changed.

  

This policy balances simplicity with correctness. Within a single day, score-once ensures monotonic progress and termination. Across day boundaries, regeneration ensures HC-8 consistency.

  

### 9.4 Backtracking Depth Limit

  

The algorithm shall implement a configurable attempt limit to bound worst-case runtime. When the limit is reached, the algorithm terminates under TC-3 (Section 10).

  

The specific numeric value of this limit is **deferred to empirical testing**. The implementation shall expose it as a configurable parameter with a sensible default. Test cases shall be designed to exercise backtracking behavior at various depths to inform the final value.

  

Possible formulations for the limit:

- Maximum total assignments attempted across the entire search.

- Maximum number of backtracks from any single decision point.

- Wall-clock time limit.

  

---

  

## 10. Termination Conditions

  

| Code | Condition | Output |

|---|---|---|

| TC-1 | **Success.** All D days assigned; daily validation passes for each day; weekly validation passes. | Complete, valid meal plan P. |

| TC-2 | **No valid plan.** Proven before search (input/pin/batch/tag/pool rejection with zero attempts) or during search when the algorithm has backtracked to the very first non-pinned decision point and all candidates at that point have been exhausted. | Failure: no valid plan exists for the given inputs. Report the best partial plan (if any) and the specific constraints that could not be satisfied. |

| TC-3 | **Attempt limit reached.** The configurable backtracking/attempt limit (Section 9.4) has been reached. TC-3 is used only with **FM-5** (never for pre-search rejection). | Failure: search space not fully explored. Return the best complete-but-invalid or best partial plan found during the search, with a summary of unmet constraints. |

| TC-4 | **Single-day mode.** When D = 1, termination occurs after daily validation (Section 6.5) **and** the same micronutrient floor check used for weekly validation (`τ × daily_RDI × D`). | If daily and floor validation pass: success (equivalent to TC-1). If floors fail and backtracking is exhausted: **FM-4**. |

  

---

  

## 11. Failure Modes

  

When the algorithm terminates without a valid plan, or rejects input-derived locks before search, it shall report a structured failure result. The failure modes are categorized as follows:

### Attribution when search ends without a plan

When the search ends without a plan and without hitting the attempt budget (TC-3 / FM-5), report the first of the following that holds. Step 1 does not depend on search order and **shall run as a static pre-check before search**, so a tagged or otherwise unfillable slot later in a day is diagnosed before FC-5 look-ahead can end the search first. Steps 2–3 run **only after search exhausts**, and replace the last-event failure code on those paths:

1. **Slot check.** Walk non-pinned slots in decision order (day-major, then slot). A slot with no recipes passing HC-1/HC-3 → **FM-1** for that slot. A slot where recipes pass HC-1/HC-3 but none satisfy the slot's required tags → **FM-TAG-EMPTY** for that slot. (Pinned slots are skipped; pin failures remain FM-3 via pinned pre-validation.)

2. **Day check.** For each day in order, ask whether any combination of eligible recipes (pinned slots fixed; free slots drawn from the step-1 HC-1/HC-3/required-tag lists) passes daily validation. The first day with no valid combination is attributed as follows: if the day has pins and the same day *without* those pins is feasible → **FM-3** (downstream pin conflict); otherwise → **FM-2**. FM-2 reports shall keep the closest-plan snapshot from search.

3. **Across-days check.** When every day has at least one valid combination, search for a sequence of day assignments that satisfies HC-8. If no HC-8-valid sequence exists → **FM-1**, reported at day level (`slot_index` null, no `eligible_recipe_count`), since every slot has candidates. If an HC-8-valid sequence exists but must-meet micronutrient floors (`τ × daily_RDI × D`, for `D > 1`) cannot be met → **FM-4**; the reported `achieved` totals come from an actual HC-8-valid sequence (the closest one found), not from per-day maxima, so at least one nutrient is listed as deficient. Otherwise a feasible plan exists that search missed; see the inconclusive fallback below.

4. **Attempt budget.** Reaching the attempt/backtrack limit without a plan or a proof of infeasibility remains **FM-5** (TC-3). This step is detected during search and is not re-attributed by steps 2–3.

**Inconclusive diagnosis.** Steps 2–3 run under a deterministic node-count budget (never wall-clock). If the budget is exhausted, a day has too many valid combinations to enumerate, primary-carb downscaling is enabled on an infeasible day check (variants are state-dependent and not modeled statically), or the diagnosis finds a feasible plan that search missed, the diagnosis is **inconclusive**: keep the search's last-event failure code and report, and attach `report.diagnosis` with `status: "inconclusive"` and a reason (`node_budget`, `day_capped`, `carb_downscaling`, or `plan_exists`). Attribution is a pure function of planner inputs with fixed iteration order, so the attributed code does not depend on which exhaustion exit search took.

  

### FM-1: Insufficient Recipe Pool

  
  
**Condition:** The recipe pool does not contain enough distinct recipes that pass hard constraint filtering (HC-1, HC-2, HC-3, HC-8, HC-9) to fill all meal slots for one or more days.

  

**Detection:** Static pre-check (attribution step 1) reports FM-1 for the first non-pinned slot with no recipes passing HC-1/HC-3. After search exhausts, attribution step 3 reports FM-1 when every day has a valid combination but HC-8 leaves no valid day sequence. During search, FC-5 (Recipe Pool Sufficiency) may also end on an empty candidate set; that last-event path is re-attributed by steps 2–3 when conclusive.

  

**Report shall include:**

- Which day(s) and slot(s) cannot be filled.

- Which hard constraints are eliminating candidates (e.g., "All recipes with cooking time ≤ 5 minutes contain excluded ingredients" or "All eligible recipes were used in non-workout slots yesterday").

- The number of eligible recipes per slot.

### FM-TAG-EMPTY: Slot Required Tags Cannot Be Satisfied

**Condition:** A non-pinned slot has `required_tag_slugs`, the recipe pool before applying the slot required-tag check is non-empty, and no candidate recipe satisfies all required slugs using planner hard-eligible tags.

**Detection:** Static pre-check (attribution step 1) reports FM-TAG-EMPTY for the first non-pinned slot whose HC-1/HC-3-eligible recipes are emptied by required tags — including when that slot is not the first free slot of its day. During search, candidate generation at canonical `SlotAddress = (day_index, slot_index)` after applying HC-9 may also emit this mode (e.g. when HC-2 removes the only tagged recipe). This mode is specific to slot-level required tags and shall not be emitted for preferred-tag mismatch.

**Report shall include:**

- `day_index` and `slot_index` for the affected slot.

- `required_tag_slugs` for that slot.

- Candidate counts before and after the required-tag check when available.

- A stable reason or fix hint explaining that no planner candidates satisfy the slot's required tags.

  

### FM-2: Daily Nutritional Infeasibility

  

**Condition:** The recipe pool contains enough recipes to fill all slots, but no combination of eligible recipes yields daily macro totals within tolerance or daily UL compliance for one or more days.

  

**Examples:**

- All high-protein recipes are also high-fat, making it impossible to meet protein targets within the fat range.

- A day's eligible recipes all contain high levels of a UL-constrained nutrient, causing every combination to violate HC-4.

  

**Detection:** After search exhausts, attribution step 2 reports FM-2 for the first day that has no valid combination of eligible recipes and that remains infeasible even with its pins removed (or that has no pins). The report keeps the closest-plan snapshot from search.

**Report shall include:**

- The day(s) that failed validation.

- The specific macro or UL violations (e.g., "Day 3: fat = 125g, exceeds max of 100g in all explored combinations").

- The closest-to-valid plan found (minimum total deviation from targets).

  

### FM-3: Pinned Meal Conflict

  

**Condition:** Pinned assignments (HC-6) consume a nutritional budget that leaves the remaining slots unable to reach daily targets, or a pinned recipe itself violates a hard constraint for its slot.

  

**Examples:**

- A pinned breakfast recipe provides 1800 of 2400 daily calories, leaving only 600 calories for the remaining three slots.

- A pinned recipe exceeds `cooking_time_max` for its slot.

- A pinned recipe contains an excluded ingredient.

- Two pinned assignments on the same day use the same recipe ID (violates HC-2).

- Two pinned non-workout recipes on consecutive days use the same recipe (violates HC-8), unless the later one is batch-locked. The failure reports the later pin's slot.

- A fully pinned day whose totals fail daily calorie, macro, ceiling, or UL validation.



**Detection:** Pinned recipes that directly violate HC-1, HC-2, HC-3, HC-5, or HC-8 are caught during pre-validation (Section 3.5) before the search begins. A fully pinned day that fails daily validation is also rejected during pre-validation with FM-3. Downstream nutritional infeasibility caused by pinned assignments that leave some free slots is detected after search exhausts via attribution step 2 (day check with vs without pins).

  

**Report shall include:**

- The specific pinned assignment causing the conflict.

- The nutritional budget remaining after pinned assignments.

- Whether the conflict is a hard constraint violation of the pinned recipe itself, or a downstream infeasibility.

*Implementation note:* `pinned_conflicts[].violation_type` is `"direct"` when a single pin breaks a hard constraint. It is `"downstream"` for an aggregate day-level failure, which includes a fully pinned day whose totals fail daily validation (detected in pre-validation, with `slot_index` and `recipe_id` null). In that case "downstream" does not mean a search step caused the failure. The report's `date` is a synthetic 1-based `day-<n>` label; `day_index` (0-based) is authoritative.

### FM-BATCH-CONFLICT: Meal-Prep Batch Lock Conflict

**Condition:** Two or more meal-prep batch locks target the same canonical `SlotAddress` with incompatible locked recipes, or otherwise cannot be normalized into a single deterministic effective pin.

**Detection:** Before search, while normalizing `U.batch_locks` into effective pinned assignments (Section 3.5).

**Report shall include:**

- The canonical `slot_address` with `day_index` and `slot_index`.

- The conflicting batch IDs and recipe IDs.

- Enough context for the caller to remove or revise one of the conflicting locks.

  

### FM-4: Weekly Micronutrient Infeasibility

  

**Condition:** Each individual day can be planned to pass daily validation, but the accumulated totals for one or more must-meet micronutrients fall below **τ × prorated RDI** (`τ × daily_RDI × D`) after all D days — i.e. below the same floor used in Section 6.6 and FC-4.

  

**Detection:** BT-3 (weekly validation failure) or FC-4 (weekly feasibility check at day boundary). After search exhausts, attribution step 3 reports FM-4 when every day is individually feasible and HC-8 admits a sequence, but must-meet micronutrient floors cannot be met (`D > 1`).

  

**Report shall include:**

- Which micronutrient(s) are deficient and by what amount (vs. **`min_req = τ × daily_RDI × D`**).

- The total achieved vs. **`min_req`** for each deficient nutrient; optionally include **`full_req = daily_RDI × D`** for comparison with the user’s full goal line.

- Whether the deficiency is marginal (close to **`min_req`**, potentially resolvable with recipe pool expansion) or structural (no combination in the pool can meet **`min_req`**).

  

### FM-5: Search Budget Exhaustion

  

**Condition:** The algorithm reached the backtracking/attempt limit (TC-3) without finding a valid plan or proving that none exists.

  

**Report shall include:**

- The number of assignments attempted and backtracks performed.

- The best plan found during the search (may be complete-but-invalid, or partial).

- The specific validation failures of the best plan.

- Indication that the search was not exhaustive — a valid plan may exist but was not found within the budget.

  

---

  

## Appendix A: Glossary

  

| Term | Definition |

|---|---|

| **Decision point** | A single `(day, slot)` pair requiring a recipe assignment. |

| **Candidate set** | The filtered set of eligible recipes for a given decision point. |

| **Daily tracker** | Running nutritional totals for a single day. |

| **Weekly tracker** | Running nutritional totals and carryover across all planned days. |

| **Pinned assignment** | A user-specified mandatory recipe-to-slot mapping. |

| **UL** | Upper Tolerable Intake — the maximum safe daily intake for a micronutrient. |

| **RDI** | Recommended Daily Intake — the target intake for a micronutrient. |

| **Carryover** | Micronutrient deficit from prior days that increases subsequent days' targets. |

| **Feasibility check** | A forward-looking test of whether remaining slots can still yield a valid plan. |

| **Hard constraint** | An inviolable requirement; any violation renders the plan invalid. |

| **Composite score** | The weighted sum of scoring components used to rank candidates. |

| **Excluded ingredient** | An ingredient the user cannot or will not eat (allergen or strong dislike). |

| **Tracked micronutrient** | A micronutrient present in `U.micronutrient_targets`; participates in scoring and shortfall reporting. |

| **Must-meet micronutrient** | A tracked micronutrient listed in `U.micronutrient_must_meet`; its weekly floor is a hard constraint. |

| **Soft goal** | A tracked micronutrient that is not must-meet; a shortfall is reported and never rejects a plan. |

| **Workout slot** | A meal slot whose `activity_context` includes `pre_workout` or `post_workout`. |

| **Non-workout slot** | A meal slot whose `activity_context` does not include `pre_workout` or `post_workout`. |

| **SlotAddress** | Canonical planner slot coordinate `(day_index, slot_index)`, both zero-based. Used for batch locks, candidate evaluation, and failure reports. |

| **Batch lock** | A meal-prep assignment that locks a recipe to a canonical `SlotAddress`. Batch locks are normalized into effective pins before search and have precedence over explicit pins. |

| **Canonical recipe tags** | Per-recipe tag slugs loaded from `recipe_tags.json` / `tags_by_id` and hydrated into planner recipes. |

| **Hard-eligible tags** | The subset of canonical recipe tags allowed for hard planner constraints: approved tags or non-LLM user/system tags. Proposed/rejected LLM tags are excluded. |

| **Required tag** | A slot-level hard tag constraint from `required_tag_slugs`; applies only during non-pinned candidate generation. |

| **Preferred tag** | A slot-level soft tag hint from `preferred_tag_slugs`; may affect scoring or ordering but never rejects a candidate. |

| **Scalable carb source** | An ingredient classified as a rice variant or potato variant per the reference lists in Section 2.3. Eligible for quantity reduction by the Primary Carb Downscaling operator. |

| **Primary carb source** | The single scalable carb source ingredient in a recipe that contributes the most carbohydrate grams. Only this ingredient may be scaled. |

| **Scaled variant** | A copy of a recipe with the primary carb source quantity reduced by a defined scaling step. Identified by `(recipe_id, scaling_step)`. Treated as the same recipe for HC-2 and HC-8 purposes. |

  

## Appendix B: REQUIRES CLARIFICATION — Open Items

  

All open items have been resolved. See Appendix C for the full resolution history.
  

## Appendix C: REQUIRES CLARIFICATION — Resolved Items

  

| # | Section | Original Item | Resolution |

|---|---|---|---|

| 1 | 2.1 | Whether a `nutrient_exemptions` field is necessary. | **Removed.** Nutrients not in `micronutrient_targets` are not tracked. Omission from the targets dict is the exemption mechanism. |

| 2 | 2.1.1 | Whether the schedule is uniform across all days or may vary per day. | **Each day may define a distinct schedule.** |

| 3 | 2.1.1 | Maximum number of meal slots permitted per day. | **8 slots per day.** |

| 4 | 3.6 | Exact multiplicative factors for activity-context macro adjustments. | **Preserve the existing implementation's factors as normative.** |

| 5 | 4 (HC-8) | Whether disliked foods are a hard exclusion or soft penalty. | **Merged with allergens into a single `excluded_ingredients` list with hard exclusion semantics. Former HC-8 removed; replaced by new HC-8 (consecutive-day repetition).** |

| 5b | 4 (HC-1) / Q10 | Is HC-1 a safety guarantee or best effort? | **Guarantee for allergies.** Allergy terms expand via `data/reference/allergen_classes.json`; dislikes stay exact. Unmatched terms warn; ingredients must be classified (coverage test + validator gate). |

| 6 | 4 (HC-2) | Whether cross-day recipe repetition should have a frequency limit. | **Yes. HC-8 added: recipes in non-workout slots cannot repeat on consecutive days. Workout-slot recipes are exempt.** |

| 7 | 5 (FC-1) | Precision of daily calorie feasibility bounds. | **Adopt ±10% tolerance from Section 6.5.** |

| 8 | 5 (FC-4) | Method for computing `max_daily_achievable(n)`. | **Resolved (C4):** maximum of nutrient n over any *valid day* for each schedule day (enumerated combinations). Loose top-M sum retained as fallback when downscaling is on or enumeration is capped. Per-slot prefix+suffix bound check added in tight mode. |

| 9 | 6.6 | Whether Omega-3:Omega-6 ratio is a hard constraint or advisory. | **Removed as special case. Omega-3 is a normal tracked micronutrient with an RDI target.** |

| 10 | 7.1 | Whether tie-breaking should include liked-food preference. | **Yes. Added as tie-breaking rule 3 (before lexicographic ID).** |

| 11 | 8.2 | Whether a separate Preference scoring component should exist. | **No. Preference addressed via exclusion (HC-1) and tie-breaking (Section 7.1) only.** |

| 12 | 8.5 | Utility of Schedule Match weight given HC-3 filtering. | **Reduced from 20 to 10 points. Freed 10 points redistributed: Satiety 10→15, Balance 10→15.** |

| 13 | 9.3 | Whether candidates should be re-scored upon backtracking. | **Score-once within a day. Candidate lists invalidated and regenerated when backtracking crosses a day boundary (for HC-8 correctness).** |

| 14 | 9.4 | Specific backtracking depth/attempt limit values. | **Deferred to empirical testing. Implementation exposes a configurable parameter.** |

| 15 | 2.2 | The Primary Carb Downscaling operator requires per-ingredient nutritional contributions for the primary carb source to be isolatable from the recipe-level total. Whether these are pre-computed and stored, or derived at scaling time from the ingredient quantity and nutrition database, is not prescribed. | **Resolved: Precomputed.** Eligible recipes shall include a stored `primary_carb_contribution` field (type `NutritionProfile`) representing the nutritional vector of the primary carb source at its original quantity, precomputed prior to planner execution. |

| 16 | 2.3 | The scalable carb source reference lists (rice variants, potato variants) require a storage location and maintenance policy. | **Resolved: `data/reference/scalable_carb_sources.json`.** Stored alongside the existing UL demographic data. Contains two keyed arrays (rice variants, potato variants). Loaded once at initialization and treated as immutable during the search. |

| 17 | 2.1.1 / 2.2 / 6.3 | Whether slot-level tag constraints are global filters, soft preferences, or planner-core per-slot checks. | **Resolved: planner-core per-slot checks.** `required_tag_slugs` are hard constraints evaluated per non-pinned slot against hard-eligible canonical recipe tags; `preferred_tag_slugs` are soft-only scoring/ordering hints. |

| 18 | 3.5 / 4 / 6.2 | Precedence among meal-prep locks, explicit pins, required tags, and scoring. | **Resolved: batch lock > explicit pin > required tags > preferred/scoring.** Batch locks are normalized into effective pins before search; required tags apply only to non-pinned candidate generation. |

| 19 | 3.3 / 8.1 | Whether a slot's `meal_type` is a hard constraint, soft preference, or label-only. | **Resolved: soft by default; strict on request.** Matching meal-role tags add a bounded `MealTypeBonus` (`w_meal_type`, tuned to keep breakfast mismatch under 10%). Mismatch never rejects a candidate. Strict slots use `required_tag_slugs`. No lunch/dinner equivalence in code — dual-role recipes carry both tags. |

| 20 | 3.5 / 4 (HC-8) | Whether HC-8 applies to meal-prep batch locks on consecutive days. | **Resolved (2026-11-02): batch-locked slots are exempt from the check.** A batch exists to repeat a meal, so the same batch may fill a slot on consecutive days. The batch recipe still counts toward HC-8 for the next day's other non-workout slots. |