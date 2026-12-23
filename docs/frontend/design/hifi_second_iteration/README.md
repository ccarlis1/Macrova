# Macrova phone prototype

Open [index.html](index.html) directly. Keep the files together. No server, API credentials or package installation is needed.

The **Prototype** picker above the phone loads independent examples and resets the working data. The circular arrow restarts the selected example. To keep changes while moving between features, use the app’s own navigation. The current day in every example is Wednesday 16 December 2026.

## Try the flows

| Start in the picker | What to try |
|---|---|
| First run · Welcome | Enter 180 lb and 2,160 kcal. Edit an answer from Review, complete setup and choose Yes. Refresh partway through and tap Get Started to resume. |
| First run · Welcome | Skip all four steps. Choose Build my own recipe, open Plan setup and follow Set your calorie target. |
| Recipes · Library | New recipe → Build a recipe. Search for quinoa with ↵, add spinach and change its unit to cup. Accept or edit the estimate, add tags and steps, then Save. |
| Builder · New | Search for garden pesto with ↵. Create the missing ingredient and save it. |
| Plan · Today | Re-plan → Breakfast. Edit the time, browse the pool, change a selection and generate. |
| Setup · Empty grid | Pin Pancakes on Sunday breakfast and keep the pin. Pin Turkey chili on Wednesday lunch. Choose Yes, place a serving over Pancakes, confirm and generate. |
| Plan · Today | Open Turkey chili, mark cooked and reopen to undo. Switch to Thursday to see reheat instructions. |
| Problem · Targets | Follow Lower your daily protein target, change it to 126 g, save and re-plan. |
| Recipes · Library | Search for Turkey, filter by favorites, edit the recipe, delete it and undo. |
| Setup · Commitments | Cancel a batch and place a new batch in one of its freed slots. |
| Tags | Create a class and add a tag. Find it in the builder’s suggestions and Plan setup → Recipe pool → Filters. |

## Visual language

Fraunces sets the wordmark, page headings and recipe names at 27, 22 and 18 px. DM Sans sets 23 px nutrition figures and 15 px body copy, with 12–14 px captions. The layout uses 16 px page margins, 8–12 px gaps, a 4 px spacing rhythm and roughly 44 px controls. At 360 px the seven meal columns are about 41 px wide and 47 px tall. Dark rounded line icons accompany hand-drawn food illustrations. A recipe photo replaces its illustration wherever available.

Warm paper (#FFFAF3) and plum (#302132) frame cranberry actions (#992348). Selected dates and recipes use outlines. Only batch meals use coloured fills. The sample assigns apricot (#FFCEA2) to Turkey chili and mint (#ABE1D2) to Lentil curry. Lavender, lemon, sky, rose and lime extend the palette. Fractions show a serving’s position even without its colour.

| Class | Dot |
|---|---|
| Cuisine | #BC501B |
| Diet | #4168BE |
| Cost level | #91660A |
| Speed | #178066 |
| Focus | #B82B77 |
| Pre-workout | #8551BD |

Required tags use near-black #201727. Preferred tags use slate #59616A. The two neutral tones communicate priority independently of the class dot and batch colours. The schedule editor also spells out which tags are required or preferred.

## Assumptions and limits

- The approved B pairing applies throughout. The shell displays one phone at a time, including on desktop. Tap any calendar date or swipe the strip. In the setup grid, tap a batch to highlight it and use Edit slot to change it. Place leftovers is the touch alternative to dragging.
- Meal cards show one serving. On a batch cook day the ingredient list shows the entire batch. Nutrition starts per serving. The supplied plan totals are 14,808 kcal, 860 g protein, 1,924 g carbs and 408 g fat. Ingredient breakdowns, cooking steps, additional examples and micronutrient amounts are illustrative. Micronutrients scale with calories.
- The prototype demonstrates the target experience described in the brief, including per-serving planning, dated plans, recipe photos, body measurements and editable tag classes. It does not change or verify production backend behaviour.
- The plan generator arranges local examples. It does not run Macrova’s planner, verify dietary safety, enforce nutritional limits or calculate feasibility. Failure examples, AI results, USDA searches, key checks and sync are simulated. Use fictitious keys only. A sample key such as demo succeeds and bad is rejected.
- Edits live in the current example. First-run progress uses local browser storage when permitted. Resetting Welcome clears that progress. Selected photos stay local to the page. No data is transmitted. Groceries stays a placeholder and the AI chat is intentionally unavailable.
- The tagline is “A simpler way to eat well.” The clickable prototype uses a local photo example for Pancakes. The prior typography comparison is retained as a design reference.


## Browser review

The 87 picker entries are starting points. Many states share one entry. For example, use **Setup · Place leftovers** to fill the final serving, **Setup · Tagged meal** to change required and preferred tags, and **Profile · Limit on** to test blank, fractional or zero limits. The picker sits outside the phone interface. All controls inside the phone work with local examples.

Chrome checks covered all 11 journeys at 360 × 800 px and checked the initial layout of every picker entry at both 360 and 430 px. Additional checks compared each day and the week against the supplied totals, tested resume, batch counts, failure links and the return from Settings to ingredient search. These checks do not constitute a full accessibility audit or testing on physical phones.

For an assisted run, choose **Setup · AI ready**, open Advanced, select AI-assisted and generate. The example uses Sesame fried rice, a variation of the sample dinner with the same ingredients and totals. It leaves pinned and batch servings intact. If there is no eligible dinner to vary, the note reports no additions.
