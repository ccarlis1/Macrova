const held = (c) =>
  Object.keys(c.pins)
    .map(Number)
    .concat(c.batches.flatMap((b) => b.slots))
function remap(c, fn) {
  for (const o of ['pins', 'req'])
    c[o] = Object.fromEntries(
      Object.entries(c[o])
        .filter(([k]) => fn(+k) >= 0)
        .map(([k, v]) => [fn(+k), v]),
    )
  c.batches = c.batches.filter((b) => b.cook < c.duration)
  c.batches.forEach((b) => (b.slots = b.slots.map(fn).filter((k) => k >= 0)))
}
const dropRow = (c, i) => remap(c, (k) => (k % 10 === i ? -1 : k % 10 > i ? k - 1 : k))
const colors = ['peach', 'mint', 'lilac', 'lemon', 'sky', 'rose', 'lime']
// This filters the named demonstration ingredients only. It is not a food safety check.
function sampleExcluded(r) {
  const ingredients = r.list.map((i) => i.name.toLowerCase()).join(' ')
  const dairy = /milk|feta|butter|yogurt/.test(ingredients.replaceAll('coconut milk', ''))
  const meat = /turkey|tuna|salmon|beef|chicken/.test(ingredients)
  const wheat = /pasta|flour|bread|tortilla/.test(ingredients)
  const match = {
    Vegetarian: meat,
    Vegan: meat || dairy || ingredients.includes('egg'),
    'Gluten-free': wheat,
    Wheat: wheat,
    Shellfish: /shrimp|prawn|crab|lobster|shellfish|clam|scallop|mussel|oyster/.test(ingredients),
    Soy: /soy|tofu|edamame|tempeh/.test(ingredients),
    'Dairy-free': dairy,
    Milk: dairy,
    Fish: /salmon|tuna/.test(ingredients),
    'Tree nut': /almond|walnut|pecan|pistachio|cashew|hazelnut|macadamia|brazil nut|tree nut/.test(
      ingredients,
    ),
  }
  return profile.restrictions.some((t) =>
    Object.hasOwn(match, t) ? match[t] : ingredients.includes(t.toLowerCase()),
  )
}
let conflict
function generate(c, first = false) {
  const loading = () =>
    screen(
      '',
      `<div class="welcome">${art(4)}<h2>${first ? 'Importing recipes and planning…' : 'Making your plan…'}</h2></div>`,
    )
  root(loading)
  setTimeout(() => {
    if (cur.view !== loading) return
    config = clone(c)
    profile.scheduleChanged = false
    day = 0
    cooked = []
    added = ''
    problem = ''
    conflict = null
    const a = eligible().filter((r) => !sampleExcluded(r))
    meals = range(c.duration).map((d) => {
      const used = new Set(),
        picks = c.schedule.rows.map((row, i) => at(c, d * 10 + i)?.id ?? c.pins[d * 10 + i])
      picks.forEach((id) => {
        if (id != null) used.add(id)
      })
      return c.schedule.rows.map((row, i) => {
        const k = d * 10 + i,
          req = [...row.tags, c.req[k]].filter(
            (t) => t && classes.some((g) => !g.soft && g.tags.includes(t)),
          )
        const options = a.filter((r) => req.every((t) => r.tags.includes(t)))
        const preferred = options
          .filter((r) =>
            row.tags.some(
              (t) => classes.some((g) => g.soft && g.tags.includes(t)) && r.tags.includes(t),
            ),
          )
          .map((r) => r.id)
        const id =
          picks[i] ??
          [
            ...preferred,
            plan[d][slots.indexOf(row.type)],
            ...options.filter((r) => r.roles.includes(row.type) || !r.roles.length).map((r) => r.id),
            ...options.map((r) => r.id),
          ].find((x) => !used.has(x) && options.some((r) => r.id === x))
        if (id == null) {
          problem = req.length && !options.length ? 'tag' : 'variety'
          conflict = {
            k,
            req,
            rowTag:
              !c.req[k] || req.find((t) => row.tags.includes(t) && !a.some((r) => r.tags.includes(t))),
          }
        } else if (picks[i] != null && !options.some((r) => r.id === id)) {
          problem = at(c, k) ? 'batch' : 'pin'
          conflict = { k, id }
        }
        used.add(id)
        return id != null && sampleExcluded(recipes[id]) ? null : id
      })
    })
    if (!a.length) problem = eligible().length ? 'exclusions' : 'empty'
    else if (profile.limitOn && +profile.limit < targets[0]) problem = 'limit'
    else if (targets[1] > 160) problem = 'target'
    if (!problem && missingRequired().length) problem = 'micro'
    if (!problem && c.mode === 'AI-assisted') {
      // Demonstrate an assisted result with a local variation of the sample dinner.
      const name = 'Sesame fried rice'
      const dinner = meals.flat().includes(8) && recipes[8]
      if (dinner && !available().some((r) => r.name === name)) {
        const variation = clone(dinner)
        variation.id = recipes.length
        variation.name = name
        variation.steps.push('Finish with a drizzle of the reserved sesame oil.')
        const slot = meals.findIndex(
          (ids, d) => ids.includes(8) && !held(c).includes(d * 10 + ids.indexOf(8)),
        )
        if (slot >= 0 && !sampleExcluded(variation)) {
          recipes.push(variation)
          pool.push(variation.id)
          meals[slot][meals[slot].indexOf(8)] = variation.id
          added = name
        }
      }
      if (!added) added = 'None'
    }
    root(home)
  }, 850)
}
const nutrientName = (i) => nutrients[i].replace(/^[A-Z](?![0-9])/, (c) => c.toLowerCase())
function requiredGoals() {
  return nutrients
    .map((_, i) => i)
    .filter((i) => i !== sodium && profile.required?.[i] && +profile.goals[i] > 0)
}
function missingRequired() {
  const kcal = total(meals.flat())[0]
  return requiredGoals().filter((i) => nutrientAmount(kcal, i) < profile.goals[i] * meals.length)
}
function advisories(kcal, n) {
  const low = nutrients
    .map((_, i) => i)
    .filter((i) => i !== sodium && nutrientAmount(kcal, i) < 0.9 * n * profile.goals[i])
  const high = +profile.goals[sodium] > 0 && nutrientAmount(kcal, sodium) > profile.goals[sodium] * n
  if (!low.length && !high) return ''
  const link = (message, i) =>
    btn(
      message + icon('back'),
      () => {
        const row = main.querySelector('.plan-micro [data-nutrient="' + i + '"]')
        row.closest('details').open = true
        row.closest('details').scrollIntoView({ block: 'start' })
        row.parentElement.scrollTop = row.offsetTop - row.parentElement.offsetTop
      },
      'advice',
    )
  const names = low.slice(0, 3).map(nutrientName)
  if (low.length > 3) names.push(low.length - 3 + ' more')
  return expand(
    'Plan generated with advisories',
    (low.length
      ? link('This plan is low in ' + new Intl.ListFormat('en').format(names) + '.', low[0])
      : '') + (high ? link('This plan exceeds your sodium limit.', sodium) : ''),
  )
}
function failure() {
  const fix = () => editProfile(0),
    poolFix = () => push(poolPage)
  const location = conflict ? slotName(conflict.k, config) : ''
  const dish = esc(recipes[conflict?.id]?.name)
  const missing = missingRequired()[0]
  const issues = {
    target: [
      'No combination of your recipes reaches your calorie and macro targets on ' +
        date(Math.min(meals.length - 1, 2)) +
        '.',
      'Lower your daily protein target',
      fix,
      'Add recipes near 720 kcal and 42 g protein',
      poolFix,
    ],
    macros: [
      'Protein and fat alone use more than your calorie target.',
      'Raise calories or lower protein',
      fix,
    ],
    limit: [
      'Your calorie limit (' +
        fmt(profile.limit) +
        ' kcal) is below your calorie target (' +
        fmt(targets[0]) +
        '), so no day can meet both.',
      'Raise the limit or lower the target',
      fix,
    ],
    empty: [
      'There are no recipes to plan with.',
      'Import the starter pack',
      pack,
      'Add recipes',
      poolFix,
    ],
    exclusions: [
      conflict
        ? 'Every recipe for ' + slotName(conflict.k, config) + ' contains something you don’t eat.'
        : 'Every recipe for Fri breakfast contains something you don’t eat.',
      'Add a recipe without it',
      () => push(library),
      'Review what you don’t eat',
      () => editProfile(1),
    ],
    variety: [
      'There aren’t enough different recipes to avoid the same meal two days in a row.',
      'Add recipes',
      poolFix,
      'Plan fewer days',
      () => setup(),
    ],
    tag: [
      conflict
        ? 'No recipe in your pool matches ' +
          esc((conflict.req || []).join(', ')) +
          ' for ' +
          location +
          '.'
        : 'Mon breakfast needs a quick recipe, and none of yours has that tag.',
      conflict?.rowTag ? 'Edit required tags for this meal' : 'Remove the tag from this meal',
      () => {
        const k = conflict?.k ?? 50
        setup(!conflict?.rowTag, k)
        if (conflict?.rowTag) rowEditor(cur.c.schedule, cur, true, false, k % 10)
        else slotMenu(cur)
      },
      'Tag a recipe',
      () => push(library),
    ],
    pin: [
      conflict
        ? 'Your pin (' + dish + ') no longer fits ' + location + '.'
        : 'Your pinned Pancakes on Sun 20 Dec don’t fit that day’s targets.',
      'Change this pin',
      () => {
        setup(true, conflict?.k ?? 40)
        slotMenu(cur)
      },
    ],
    batch: [
      conflict
        ? 'Your ' + dish + ' batch no longer fits ' + location + '.'
        : 'Your Turkey chili batch doesn’t fit Sat 19 Dec.',
      'Move or cancel this batch',
      () => setup(true, conflict?.k ?? 31),
    ],
    micro: [
      missing == null
        ? ''
        : 'Your recipes can’t provide enough ' + nutrientName(missing) + ', which you set as required.',
      'Stop requiring it',
      () => openGoal(missing),
      'Add recipes',
      poolFix,
    ],
    budget: [
      'Macrova ran out of attempts before finding a plan. One may still exist.',
      'Try fewer days or fewer pins',
      () => setup(),
    ],
  }
  return (
    '<div class="failure"><h3>We couldn’t fill your plan</h3>' +
    list(problem.split(','), (id) => {
      let [t, l, f, l2, f2] = issues[id]
      return hint(t) + btn(l, f) + (l2 ? btn(l2, f2) : '')
    }) +
    '</div>'
  )
}
function home(s) {
  const c = config,
    d = day,
    ids = meals[d] || [],
    n = meals.length
  const move = (j) => {
    day = Math.min(n - 1, Math.max(0, j))
    s.scroll = 0
    paint(false)
  }
  const bad =
    conflict && ['tag', 'pin', 'batch', 'variety', 'exclusions'].includes(problem)
      ? weekday(conflict.k)
      : problem === 'batch'
        ? 3
        : problem === 'pin'
          ? 4
          : problem === 'tag'
            ? 5
            : Math.min(n - 1, 2)
  s.after = () => {
    if ($('.week')) swipe($('.week'), (x) => move(d + x))
  }
  let html = tabs(['Meals', 'Groceries'], s.tab || 0, (i) => {
    s.tab = i
    paint()
  })
  if (s.tab) html += title('Groceries') + hint('Your shopping list and prep checklist are coming soon.')
  else if (!n)
    html +=
      title('Let’s plan your meals') +
      (available().length
        ? ''
        : hint('Start with a few recipes to plan from.') +
          primary('Build a recipe', () => editRecipe()) +
          secondary('Import the starter pack', pack)) +
      btn('Plan setup', () => setup()) +
      ai('Plan with words')
  else {
    html += `<div class="row date"><h1>${d ? date(d) : 'Today, 16 Dec'}</h1>${btn(icon('calendar') + ' Re-plan', () => setup())}</div><div class="week">${list(
      range(n),
      (j) =>
        btn(
          days[j] +
            `<b>${16 + j}</b><span class="dots">${list(
              c.batches.filter((b) => b.slots.some((k) => weekday(k) === j) || b.cook === j),
              (b) => `<i class="${b.color}"></i>`,
            )}</span>` +
            (problem && problem !== 'micro' && bad === j ? '!' : ''),
          () => move(j),
          (d === j ? 'selected ' : '') + (j ? '' : 'today'),
        ),
    )}</div>`
    if (s.ended) html += box('This plan has ended.' + btn('Plan again', () => setup()))
    if (added) html += box('Recipe(s) added: ' + esc(added))
    if (s.goalsUpdated) html += box('Goals saved. Re-plan to use them.' + btn('Re-plan', () => setup()))
    if (problem) html += failure()
    const tasks = c.batches.filter((b) => b.cook === d)
    html += list(
      tasks,
      (b) =>
        `<div class="row task">${icon('pot')} Cook ${b.n} servings of ${esc(recipes[b.id].name)}</div>`,
    )
    if (ids.some((x) => x != null)) html += dark(stats(total(ids)))
    const items = c.schedule.rows.map((row, i) => {
      const id = ids[i],
        k = 10 * d + i,
        b = at(c, k),
        r = recipes[id],
        pin = c.pins[k] != null
      const needsAttention =
        problem &&
        bad === d &&
        (conflict
          ? conflict.k === k
          : problem === 'batch'
            ? k === 31
            : ['pin', 'tag', 'exclusions'].includes(problem) && !i)
      const content = !r
        ? box(row.type + ' · ' + row.time + error('No matching recipe'))
        : btn(
            picture(r) +
              `<div><div class="meta">${row.type} · ${row.time}${pin ? icon('pin') : ''}</div><h3>${esc(r.name)}</h3>${macros(r.v)}${b ? `<div class="chip"><b>${b.slots.indexOf(k) + 1}/${b.n}</b> ${icon('pot')} ${b.cook === d ? 'Cook today' : 'Reheat'}</div>` : ''}${cooked.includes(k) ? '<div>✓ Cooked</div>' : ''}${needsAttention ? error('Needs attention') : ''}</div>`,
            () => push(detail, { r, k }),
            'meal ' + (b?.color || '') + (pin ? ' pinned' : ''),
          )
      return [row.time, content]
    })
    for (const w of c.schedule.work)
      if (w.split === 'Weekly' ? w.days.includes(d) : d % w.interval === 0)
        items.push([w.time, `<div class="work">${icon('work')} Workout · ${w.time}</div>`])
    const totals = total(meals.flat())
    html +=
      items
        .sort((a, b) => a[0].localeCompare(b[0]))
        .map((x) => x[1])
        .join('') +
      expand('Plan totals', dark(stats(totals, n)) + micro(totals[0], n)) +
      (!problem ? advisories(totals[0], n) : '') +
      ai('Plan with words')
  }
  return screen(appBar(), html, nav(0))
}
function setup(jump = false, k = null) {
  const c = meals.length ? clone(config) : base()
  c.mode = 'Standard'
  if (!meals.length || profile.scheduleChanged) {
    c.schedule = clone(profile.schedule)
    remap(c, (x) => (x % 10 < c.schedule.rows.length ? x : -1))
  }
  push(setupPage, { c, jump, k })
}
function setupPage(s) {
  const { c } = s
  function resize(n) {
    const apply = () => {
      c.duration = n
      remap(c, (k) => (weekday(k) < n ? k : -1))
      s.k = null
      paint()
    }
    if (held(c).some((k) => weekday(k) >= n))
      confirmAction(
        'Shorten this plan?',
        'Pins and batch servings after ' + date(n - 1) + ' will be removed.',
        'Shorten plan',
        apply,
      )
    else apply()
  }
  const actionButton = !targets[0]
    ? primary('Set your calorie target', () => editProfile(0))
    : nutritionErrors(profile).some(Boolean)
      ? primary('Fix your Profile macros first', () => editProfile(0))
      : !eligible().length
        ? primary('Add recipes to your pool', () => push(poolPage))
        : !c.schedule.rows.length
          ? primary('Add a meal', () => rowEditor(c.schedule, s, true, false, 0))
          : primary('Generate plan', () => generate(c))
  s.after = () => {
    if (s.jump) {
      $('#commit').scrollIntoView()
      s.jump = false
    }
  }
  return sheet(
    'Plan setup',
    subtitle('Duration') +
      hint('Starts today, Wed 16 Dec · ' + c.duration + (c.duration === 1 ? ' day' : ' days')) +
      '<div class="week duration">' +
      list(range(7), (i) => chip(i + 1, c.duration === i + 1, () => resize(i + 1))) +
      '</div>' +
      scheduleUI(c.schedule, s, true) +
      line('Recipe pool', eligible().length + ' recipes in your pool', () => push(poolPage)) +
      '<div id="commit">' +
      commitments(s) +
      '</div>' +
      line('Nutrition targets · Edit in Profile', targets[0] ? macros(targets) : 'Not set', () =>
        editProfile(0),
      ) +
      list(requiredGoals(), (i) =>
        line(
          nutrients[i] + ' required',
          profile.goals[i] + ' ' + unit(i) + ' daily · Edit in Profile',
          () => openGoal(i),
        ),
      ) +
      expand(
        'Advanced',
        wrap(
          chip('Standard', c.mode === 'Standard', () => {
            c.mode = 'Standard'
            paint()
          }) +
            (keys.ai
              ? chip('AI-assisted', c.mode === 'AI-assisted', () => {
                  c.mode = 'AI-assisted'
                  paint()
                })
              : ai('AI-assisted', true)),
        ),
      ),
    actionButton,
  )
}
function commitments(s) {
  const { c, k } = s,
    b = at(c, k),
    rows = c.schedule.rows,
    dates = range(c.duration)
  const count = (d) => held(c).filter((x) => weekday(x) === d).length
  const label = (d) => count(d) + ' of ' + rows.length + ' meals set'
  function tap(x) {
    s.k = x
    paint()
    if (!at(c, x)) slotMenu(s)
  }
  function cancel(a) {
    confirmAction(
      'Cancel ' + esc(recipes[a.id].name) + '?',
      'All its slots will be free.',
      'Cancel batch',
      () => {
        toggle(c.batches, a)
        s.k = null
        paint()
      },
      'Keep batch',
    )
  }
  const grid = `<div class="grid" style="--days:${c.duration}"><small>Dec</small>${list(dates, (d) => btn(days[d] + '<b>' + (16 + d) + '</b>', () => pop(date(d), hint(label(d))), ''))}
 ${list(
   rows,
   (row, i) =>
     `<div>${icon(['sun', 'noon', 'moon', 'pot'][roles.indexOf(row.type)])}<small style="display:block">${row.time}</small></div>` +
     list(dates, (d) => {
       const x = d * 10 + i,
         a = at(c, x),
         pin = c.pins[x] != null
       return btn(
         (a ? a.slots.indexOf(x) + 1 + '/' + a.n : pin ? icon('pin') : '') +
           (c.req[x] ? '<span class="tiny">' + icon('tag') + '</span>' : ''),
         () => tap(x),
         'cell ' +
           (a?.color || '') +
           (pin ? ' pinned' : '') +
           (a && a === b ? ' focus' : '') +
           (k === x ? ' chosen' : ''),
         `aria-label="${slotName(x, c)}" ondragover="event.preventDefault()" data-drop="${action(() => {
           if (s.drag)
             place(s, s.drag, x, () => {
               s.k = x
               paint()
             })
         })}"`,
       )
     }),
 )}</div>`
  return (
    title('Your commitments') +
    hint('Tap a slot to set a meal. Macrova fills the rest.') +
    grid +
    (k != null
      ? `<div class="row"><div><b>${slotName(k, c)}</b>${hint(esc(recipes[b?.id ?? c.pins[k]]?.name || 'Free') + ' · ' + label(weekday(k)))}${c.req[k] ? tag(c.req[k]) : ''}</div>${btn('Edit slot', () => slotMenu(s))}</div>` +
        (count(weekday(k)) === rows.length
          ? error('Macrova can no longer adjust this day to hit your targets.')
          : '')
      : list(Object.keys(c.req), (x) =>
          btn(
            icon('tag') + slotName(x, c) + ' requires ' + tag(c.req[x]),
            () => tap(+x),
            'tiny compact',
          ),
        )) +
    `<div class="row"><h2>Batches</h2>${btn(plus + ' New batch', () => batchPage(s))}</div>` +
    list(
      c.batches,
      (a) =>
        `<div class="batch ${a.color}" draggable="true" data-dragstart="${action((v, el, e) => {
          s.drag = a
          e.dataTransfer.setData('text', 'Serving')
        })}"><div class="row"><h3>${esc(recipes[a.id].name)}</h3><small>${icon('pot')} ${date(a.cook)}</small></div>${expand(
          countText(a),
          list(a.slots, (x, j) =>
            btn(
              j + 1 + '/' + a.n + ' · ' + slotName(x, c),
              () => {
                tap(x)
                $('#commit').scrollIntoView()
              },
              '',
            ),
          ),
          a === b,
        )}<div class="row">${btn(a.slots.length < a.n ? 'Place leftovers' : 'Edit servings', () => batchPage(s, a), '')}${btn('Cancel', () => cancel(a), '')}</div></div>`,
    ) +
    `<div class="row"><h2>Pins</h2>${btn('Clear all pins', () => {
      c.pins = {}
      paint()
    })}</div>` +
    (list(Object.keys(c.pins), (x) =>
      line(icon('pin') + esc(recipes[c.pins[x]].name), slotName(x, c), () => tap(+x)),
    ) || hint('No pinned meals'))
  )
}
function slotMenu(s) {
  const { c, k } = s,
    b = at(c, k),
    old = recipes[b?.id ?? c.pins[k]]
  function free() {
    delete c.pins[k]
    if (b) toggle(b.slots, k)
  }
  function pin(r) {
    const apply = () => {
      free()
      c.pins[k] = r.id
      paint()
      if (r.n > 1)
        pop(
          esc(r.name) + ' makes ' + r.n + ' servings.',
          hint('Plan the other ' + (r.n - 1) + '?') +
            primary('Yes', () => {
              delete c.pins[k]
              const a = newBatch(c, r, weekday(k))
              a.slots.push(k)
              c.batches.push(a)
              paint()
              batchPage(s, a)
            }) +
            btn('No, keep pin', () => dialog.close()),
        )
    }
    if (old)
      confirmAction(
        'Replace ' +
          (b ? 'serving ' + (b.slots.indexOf(k) + 1) + ' of ' : 'your pin · ') +
          esc(old.name) +
          ' with ' +
          esc(r.name) +
          '?',
        b ? 'The serving becomes a leftover.' : '',
        'Replace',
        apply,
      )
    else apply()
  }
  function choose() {
    pop(
      'Pin a recipe',
      list(available(), (r) => {
        const nearby = c.batches.find(
          (a) => a.id === r.id && a.slots.some((x) => Math.abs(weekday(x) - weekday(k)) === 1),
        )
        const why =
          blocked(r) ||
          (sampleExcluded(r) ? 'Excluded in Profile' : '') ||
          unfit(c, r, k) ||
          (nearby ? 'Adjacent to this batch' : '')
        return (
          btn(
            '<span>' + esc(r.name) + '<small>' + esc(why) + '</small></span>',
            why ? null : () => pin(r),
            'line',
          ) +
          (nearby && why === 'Adjacent to this batch'
            ? btn('Add it to the batch?', () => batchPage(s, nearby))
            : '')
        )
      }),
    )
  }
  pop(
    slotName(k, c),
    hint(esc(old?.name || 'Free')) +
      primary('Pin a recipe', choose) +
      (old
        ? btn('Unpin', () => {
            free()
            paint()
          })
        : '') +
      btn('Set required tag', () =>
        pop(
          'Required tag',
          tagOptions(
            [c.req[k]],
            (t) => {
              c.req[k] = t
              paint()
            },
            true,
          ),
        ),
      ) +
      (c.req[k]
        ? btn('Remove ' + tag(c.req[k]), () => {
            delete c.req[k]
            paint()
          })
        : '') +
      list(
        c.batches.filter((a) => a.slots.length < a.n),
        (a) => {
          const why = placementReason(c, a, k)
          return btn(
            'Place ' + esc(recipes[a.id].name) + (why ? '<small>' + esc(why) + '</small>' : ''),
            why ? null : () => place(s, a, k, () => paint()),
            'line',
          )
        },
      ),
  )
}
function unfit(c, r, k) {
  const req = [c.req[k], ...c.schedule.rows[k % 10].tags].find(
    (t) => t && classes.some((g) => !g.soft && g.tags.includes(t)) && !r.tags.includes(t),
  )
  return req
    ? 'Missing ' + req
    : held(c).some((x) => x !== k && weekday(x) === weekday(k) && (at(c, x)?.id ?? c.pins[x]) === r.id)
      ? 'Already on this day'
      : ''
}
function newBatch(c, r, cook = 0) {
  return {
    id: r.id,
    n: r.n,
    cook,
    slots: [],
    color:
      colors.find((t) => !c.batches.some((a) => a.color === t)) ||
      colors[c.batches.length % colors.length],
  }
}
function placementReason(c, b, k) {
  return sampleExcluded(recipes[b.id])
    ? 'Excluded in Profile'
    : weekday(k) < b.cook
      ? 'Before cook date'
      : at(c, k)
        ? 'Held by a batch'
        : b.slots.length >= b.n
          ? 'All servings assigned'
          : unfit(c, recipes[b.id], k)
}
function place(s, b, k, done) {
  const c = s.c,
    r = recipes[b.id],
    why = placementReason(c, b, k)
  if (why) return pop('Choose another slot', hint(esc(why)))
  const apply = () => {
    delete c.pins[k]
    b.slots.push(k)
    b.slots.sort((a, b) => a - b)
    done()
    if (held(c).filter((x) => weekday(x) === weekday(k)).length === c.schedule.rows.length)
      pop(
        date(weekday(k)) + ' is full',
        hint('Macrova can no longer adjust this day to hit your targets.') +
          btn('Got it', () => dialog.close()),
      )
  }
  if (c.pins[k] != null)
    confirmAction(
      'Replace your pin (' +
        esc(recipes[c.pins[k]].name) +
        ') with serving ' +
        (b.slots.length + 1) +
        ' of ' +
        esc(r.name) +
        '?',
      '',
      'Replace pin',
      apply,
      'Keep pin',
    )
  else apply()
}
function batchPage(parent, orig) {
  const c = clone(parent.c),
    options = available().filter((r) => r.n >= 2 && !blocked(r))
  if (!options.length)
    return pop(
      'No batch recipes',
      hint('You need a recipe with at least two servings.') + btn('Open Library', () => push(library)),
    )
  let b = orig
    ? c.batches[parent.c.batches.indexOf(orig)]
    : newBatch(c, options.find((r) => r.id === 4) || options[0])
  if (!orig) c.batches.push(b)
  function view() {
    const r = recipes[b.id]
    return sheet(
      orig ? 'Place leftovers' : 'New batch',
      hint('Cook once, eat it in several planned meals') +
        (orig
          ? title(esc(r.name))
          : select(
              'Recipe',
              options.map((x) => x.name),
              r.name,
              (v) => {
                Object.assign(
                  b,
                  newBatch(
                    parent.c,
                    options.find((x) => x.name === v),
                  ),
                )
                paint()
              },
            )) +
        (!pool.includes(r.id)
          ? error('This recipe isn’t in your pool.') +
            btn('Add to pool', () => {
              pool.push(r.id)
              paint()
            })
          : '') +
        hint('To double a batch, change the recipe’s servings.') +
        subtitle('Cook date') +
        wrap(
          list(range(c.duration), (d) =>
            chip(
              date(d),
              b.cook === d,
              b.slots.some((k) => weekday(k) < d)
                ? null
                : () => {
                    b.cook = d
                    paint()
                  },
            ),
          ),
        ) +
        (b.slots.length
          ? hint('Cook by the first assigned meal. Tap a serving to free its slot.')
          : '') +
        list(
          range(c.duration),
          (d) =>
            subtitle(date(d)) +
            list(c.schedule.rows, (row, i) => {
              const k = 10 * d + i,
                own = b.slots.includes(k),
                why = own ? '' : placementReason(c, b, k)
              return btn(
                row.type +
                  ' · ' +
                  row.time +
                  '<small>' +
                  esc(
                    own ? b.slots.indexOf(k) + 1 + '/' + b.n : why || recipes[c.pins[k]]?.name || 'Free',
                  ) +
                  '</small>',
                why
                  ? null
                  : () => {
                      if (own) {
                        toggle(b.slots, k)
                        paint()
                      } else place({ c }, b, k, () => paint())
                    },
                'line ' + (own ? b.color : ''),
              )
            }),
        ),
      hint(b.slots.length + ' of ' + b.n + ' servings assigned') +
        primary('Done', () => {
          parent.c = c
          parent.k = b.slots[0]
          back()
        }),
    )
  }
  push(view)
}
