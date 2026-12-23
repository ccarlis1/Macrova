const groups = ['Not set', 'Adult male (19–50)', 'Adult female (19–50)', 'Pregnancy', 'Lactation']
const steps = [
  'Welcome',
  'About you',
  'Schedule',
  'Nutrition',
  'What you don’t eat',
  'Review',
  'Starter pack',
]
const parts = [2, 3, 0, 1]
const snapshot = () => {
  try {
    return JSON.parse(localStorage.macrovaStudy || 'null')
  } catch {
    return null
  }
}
function persist(s) {
  try {
    localStorage.macrovaStudy = JSON.stringify({
      p: s.p,
      step: s.step || s.resume,
      answered: s.answered,
      skip: s.skip,
      done: s.done,
    })
  } catch {}
}
function welcome(s) {
  return screen(
    '',
    `<div class="welcome">${brand}<div class="still">${art(0)}${art(4)}${art(8)}</div><h1>A week of meals,<br>made for you.</h1><small>Placeholder tagline and illustration</small></div>`,
    foot(
      primary('Get Started', () => {
        s.step = s.resume || 1
        persist(s)
        paint()
      }),
    ),
  )
}
function onboard(s) {
  if (!s.step) {
    s.after = () =>
      swipe($('section'), (x) => {
        if (x > 0) {
          s.step = s.resume || 1
          persist(s)
          paint()
        }
      })
    return welcome(s)
  }
  const step = s.step,
    id = parts[step - 1],
    p = s.p
  function move(next, skip = false) {
    if (id != null) {
      s.skip[step] = skip && !s.answered[step]
      if (id === 0 && !s.skip[step] && nutritionErrors(p).some(Boolean)) {
        s.validate = true
        paint()
        return
      }
    }
    if (step === 5 && next === 6) {
      s.done = true
      commitProfile(p, s)
      clearSample()
    }
    if (!next) s.resume = step
    s.step = s.edit && next > step ? 5 : next
    s.edit = false
    s.validate = false
    s.open = null
    s.scroll = 0
    persist(s)
    paint(false)
  }
  s.changed = () => {
    s.answered[step] = true
    s.skip[step] = false
    persist(s)
    const b = $('#skip')
    if (b) b.textContent = 'Keep & skip'
  }
  s.after = () => {
    if (step < 6)
      swipe($('section'), (direction) => {
        if (!dialog.open) move(step + direction)
      })
  }
  const head = `<header>${linkIcon('back', 'Back', () => move(step - 1))}<div class="progress">${list(range(6), (i) => `<i class="${i < step ? 'past' : ''}"></i>`)}</div>${step < 5 ? btn(s.answered[step] ? 'Keep & skip' : 'Skip', () => move(step + 1, true), 'link compact', 'id="skip"') : '<span class="icon"></span>'}</header>`
  if (step === 6)
    return screen(
      head,
      '<h1 class="title">Start from a starter pack of recipes?</h1>' +
        hint('We’ll import the recipes and make your first plan.'),
      foot(
        primary('Yes', () => {
          recipes.splice(0, recipes.length, ...clone(starter))
          pool = recipes.map((r) => r.id)
          config = base()
          generate(config, true)
        }) + btn('Build my own recipe', () => root(home), 'link full'),
      ),
    )
  return screen(
    head,
    `<div class="slide" data-step="${step}"><h1 class="title">${steps[step]}</h1>${
      step === 5
        ? hint('Here’s what will be saved to your profile.') +
          list(parts, (i, j) =>
            line(steps[j + 1], s.skip[j + 1] ? 'Skipped' : summary(p, i, true), () => {
              s.edit = true
              s.step = j + 1
              s.open = null
              paint(false)
            }),
          )
        : profileForm(s, id)
    }</div>`,
    foot(
      primary(step === 5 ? 'Complete' : s.edit ? 'Return to review' : 'Continue', () => move(step + 1)),
    ),
  )
}
function clearSample() {
  recipes.forEach((r) => (r.deleted = true))
  pool = []
  meals = []
  config = base()
  keys = { ai: false, usda: false }
  problem = ''
  day = 0
}
function commitProfile(p, s) {
  profile = clone(p)
  if (s?.skip[2]) profile.scheduleSkipped = true
  if (s?.skip[2]) profile.schedule = { rows: clone(defaultSchedule.rows), work: [] }
  if (s?.skip[3]) profile.nutrition = ['', '', '', '']
  targets = profile.nutrition.map(Number)
}
function summary(p, i, review = false) {
  const empty = review ? 'Skipped' : 'Not set'
  if (i === 0)
    return p.nutrition[0]
      ? [
          fmt(p.nutrition[0]) + ' kcal',
          ...p.nutrition
            .slice(1)
            .map((v, i) => (v === '' ? empty : fmt(v) + 'g') + ' ' + ['protein', 'carbs', 'fat'][i]),
        ].join(' · ') +
          (p.limitOn ? ' · Limit ' + p.limit + ' kcal' : review ? ' · No calorie limit' : '')
      : empty
  if (i === 1) return esc(p.restrictions.join(', ') || empty)
  if (i === 2)
    return [
      p.name || 'Name ' + empty,
      p.height || 'Height ' + empty,
      p.weight ? p.weight + ' lb' : 'Weight ' + empty,
      p.group === 'Not set' ? 'Group ' + empty : p.group,
    ]
      .map(esc)
      .join(' · ')
  if (i === 3 && p.scheduleSkipped) return empty
  if (i === 3)
    return (
      [
        ...p.schedule.rows.map((r) => r.type + ' ' + r.time),
        ...p.schedule.work.map((r) => 'Workout ' + r.time + ' · ' + splitText(r)),
      ].join(' · ') || empty
    )
  return [keys.usda ? 'USDA connected' : 'USDA not set', keys.ai ? 'AI connected' : 'AI not set'].join(
    ' · ',
  )
}
function profilePage(s) {
  return screen(
    '<header><h1>Profile</h1></header>',
    (s.saved ? box(tick + ' Saved · ' + s.saved) : '') +
      list(titles, (t, i) => line(t, summary(profile, i), () => editProfile(i))),
    nav(2),
  )
}
function editProfile(id, after) {
  push(profileEdit, { p: clone(profile), id, returnTo: after, changed: () => {}, checks: {} })
}
function profileEdit(s) {
  const save = () => {
    if (s.id === 0 && (!+s.p.nutrition[0] || nutritionErrors(s.p).some(Boolean))) {
      s.validate = true
      paint()
      return
    }
    commitProfile(s.p)
    if (s.id === 3) {
      profile.scheduleChanged = true
      profile.scheduleSkipped = false
    }
    if (stack.at(-1)) stack.at(-1).saved = titles[s.id]
    back()
    s.returnTo?.()
  }
  return screen(bar(titles[s.id]), profileForm(s, s.id), foot(primary('Save', save)))
}
function profileForm(s, i) {
  const p = s.p,
    change = (key, v) => {
      p[key] = v
      if (key === 'weight' && p.nutrition[0] && !p.custom) {
        const n = p.nutrition
        n[1] = v ? Math.round(0.7 * v) : ''
        n[2] = v ? Math.max(0, Math.round((n[0] - 4 * n[1] - 9 * n[3]) / 4)) : ''
      }
      s.changed()
    }
  if (i === 0) return nutritionForm(s)
  if (i === 1) {
    const choose = (t) => {
      toggle(p.restrictions, t)
      s.changed()
      paint()
    }
    const extra = p.restrictions.filter((t) => !flags.includes(t) && !allergens.includes(t))
    const submit = () => {
      const t = $('#avoid').value.trim()
      if (t && !p.restrictions.includes(t)) choose(t)
    }
    return (
      hint('Allergies, dietary preferences and foods you dislike apply to every plan.') +
      list(
        [flags, allergens],
        (a, j) =>
          subtitle(j ? 'Allergies' : 'Dietary preferences') +
          '<div class="wrap">' +
          list(a, (t) => chip(t, p.restrictions.includes(t), () => choose(t))) +
          '</div>',
      ) +
      subtitle('Anything else?') +
      `<div class="row"><input id="avoid" placeholder="Add a food" data-keydown="${action((v, el, e) => {
        if (e.key === 'Enter') submit()
      })}">${linkIcon('plus', 'Add food', submit)}</div>` +
      list(
        extra,
        (t) =>
          btn(esc(t) + ' ×', () => choose(t)) +
          (!known.includes(t.toLowerCase())
            ? error(
                'We don’t recognise “' +
                  esc(t) +
                  '”. It won’t be excluded. Check the spelling or try another name.',
              )
            : ''),
      )
    )
  }
  if (i === 2) {
    return (
      field('Name', p.name, (v) => change('name', v)) +
      hint('How should Macrova greet you?') +
      line('Height', p.height || 'Choose height', () => heightPicker(s)) +
      hint('Keep your measurements together in your profile.') +
      field('Body weight (lb)', p.weight, (v) => change('weight', v), 'number', 'min="1"') +
      hint('Your weight helps us suggest a protein target.') +
      select('Demographic group', groups, p.group, (v) => {
        change('group', v)
        if (v !== 'Not set' && !p.goals.some(Number)) fillGoals(s)
        else paint()
      }) +
      hint('This sets micronutrient goals and the daily upper limits respected in every plan.') +
      (s.step
        ? ''
        : subtitle('Daily micronutrients') +
          hint(
            'Defaults leave out vitamin D, omega-3 and omega-6. Enter a value to add any goal. Your own goals are kept.',
          ) +
          (s.loading
            ? hint('Loading defaults…')
            : s.failed
              ? error('Couldn’t load defaults.') + btn('Retry', () => fillGoals(s))
              : goalFields(p.goals)))
    )
  }
  if (i === 3)
    return (
      hint('Every plan starts with this schedule. You can adjust it for one plan in Plan setup.') +
      scheduleUI(p.schedule, s)
    )
  return (
    hint('Use sample keys here. Checks are simulated. Macrova works without AI.') +
    list(
      ['usda', 'ai'],
      (k, j) =>
        subtitle(j ? 'AI provider' : 'USDA ingredient search') +
        (j ? select('Provider', ['OpenAI-compatible'], 'OpenAI-compatible', () => {}) : '') +
        hint(
          j
            ? 'Unlock AI match and AI-assisted planning.'
            : 'Search USDA for ingredients beyond your recent list.',
        ) +
        field(
          'API key',
          '',
          () => {},
          'password',
          `autocomplete="off" id="${k}" placeholder="Demo key"`,
        ) +
        btn('Check key', () => {
          let val = $('#' + k).value
          s.checks[k] = 'Checking…'
          paint()
          setTimeout(() => {
            keys[k] = val.length >= 4 && !/bad|invalid/i.test(val)
            s.checks[k] = keys[k] ? 'Key works' : 'Key rejected. Try a different key.'
            if (cur === s) paint()
          }, 650)
        }) +
        hint(s.checks[k] || (keys[k] ? 'Key works' : 'No key added')) +
        (keys[k]
          ? btn('Remove key', () => {
              keys[k] = false
              s.checks[k] = ''
              paint()
            })
          : ''),
    )
  )
}
const flags = ['Vegetarian', 'Vegan', 'Gluten-free', 'Dairy-free'],
  allergens = [
    'Peanut',
    'Tree nut',
    'Milk',
    'Egg',
    'Wheat/gluten',
    'Soy',
    'Fish',
    'Shellfish',
    'Sesame',
  ],
  known = [
    'spinach',
    'turkey',
    'onion',
    'tomato',
    'rice',
    'beef',
    'mushrooms',
    'cilantro',
    'garlic',
    'pork',
  ]
function heightPicker(s) {
  const a = range(49).map((i) => Math.floor((i + 48) / 12) + '′ ' + ((i + 48) % 12) + '″')
  pop(
    'Height',
    `<div class="wheel">${list(a, (h) => btn(h, (_, el) => el.scrollIntoView({ block: 'center' }), 'full'))}</div>` +
      primary('Done', () => {
        s.p.height = a[Math.round($('.wheel').scrollTop / 44)]
        s.changed()
        paint()
      }),
  )
  $('.wheel').scrollTop = 44 * (s.p.height ? a.indexOf(s.p.height) : 20)
}
function fillGoals(s) {
  s.failed = false
  s.loading = true
  paint()
  setTimeout(() => {
    s.loading = false
    if (!s.p.goals.some(Number)) s.p.goals = goals.map((x) => x || '')
    if (s === cur) paint()
  }, 650)
}
function goalFields(arr) {
  return list(['Vitamins', 'Minerals', 'Other'], (g, j) =>
    expand(
      g,
      list(nutrients, (t, i) =>
        (i < 12 ? 0 : i < 22 ? 1 : 2) !== j
          ? ''
          : field(
              t + (i === 19 ? ' limit' : '') + ' (' + unit(i) + ')',
              arr[i] || '',
              (v) => (arr[i] = v),
              'number',
              'min="0" class="short"',
            ),
      ),
    ),
  )
}
function nutritionErrors(p) {
  const [c, a, b, f] = p.nutrition,
    used = 4 * a + 9 * f
  return [
    p.nutrition.some((x) => +x < 0)
      ? 'Use positive amounts or zero.'
      : used > +c
        ? 'Protein and fat already use ' + fmt(used) + ' of your ' + fmt(c) + ' kcal'
        : '',
    p.limitOn && !/^[1-9]\d*$/.test(p.limit) ? 'Enter a positive whole number for your limit.' : '',
  ]
}
function nutritionForm(s) {
  const p = s.p,
    v = p.nutrition
  function refresh(i, x, percent = false) {
    if (i === 0) {
      v[0] = x
      if (!p.custom) {
        v[1] = x && p.weight ? Math.round(0.7 * p.weight) : ''
        v[3] = x ? Math.round(x / 36) : ''
      }
      v[2] = x && v[1] !== '' ? Math.max(0, Math.round((x - 4 * v[1] - 9 * v[3]) / 4)) : ''
    } else {
      p.custom = true
      v[i] = percent ? Math.round((v[0] * x) / 100 / (i === 3 ? 9 : 4)) : x
      v[0] = 4 * v[1] + 4 * v[2] + 9 * v[3]
    }
    s.changed()
    const a = document.activeElement,
      idx = [...$('#nutrition').querySelectorAll('input')].indexOf(a)
    if (idx < 0) return paint()
    const html = nutritionForm(s)
    $('#nutrition').outerHTML = html
    const next = $('#nutrition').querySelectorAll('input')[idx]
    next.focus({ preventScroll: true })
    next.value = x
  }
  const [e, l] = nutritionErrors(p)
  return `<div id="nutrition">${field('Daily calorie target (kcal)', v[0], (x) => refresh(0, x), 'number', 'min="1"')}${error(e || (s.validate && !+v[0] && 'Enter your daily calorie target.'))}
 ${
   v[0] && !p.weight
     ? hint('Add your weight for a protein recommendation, or enter your macros yourself.') +
       field(
         'Body weight (lb)',
         p.weight,
         (x) => {
           p.weight = x
           s.changed()
         },
         'number',
       ) +
       btn('Suggest split', () => {
         p.custom = false
         refresh(0, v[0])
       })
     : ''
 }
 ${subtitle(p.custom ? 'Your split' : 'Recommended split')}${hint('We recommend 0.7 g of protein per lb, 25% of calories from fat and the rest from carbs. Edit grams or percentages to change the total.')}
 ${list(['Protein', 'Carbs', 'Fat'], (t, j) => {
   let i = j + 1
   return `<div class="pair">${field(t + ' (g)', v[i], (x) => refresh(i, x), 'number')}${field('% of calories', +v[0] && v[i] !== '' ? Math.round((v[i] * (i === 3 ? 9 : 4) * 100) / v[0]) : '', (x) => refresh(i, x, true), 'number')}</div>`
 })}
 ${
   p.custom
     ? btn('Use recommended split', () => {
         p.custom = false
         refresh(0, v[0])
       })
     : ''
 }
 ${subtitle('Calorie limit')}${btn((p.limitOn ? '✓ ' : '○ ') + 'Never go above', () => {
   p.limitOn = !p.limitOn
   s.changed()
   paint()
 })}
 ${hint('For a calorie deficit, set a limit below your daily requirement. Every day stays at or below this number.')}
 ${
   p.limitOn
     ? field(
         'Limit (kcal)',
         p.limit,
         (x) => {
           p.limit = x
           s.changed()
           $('#limitError').innerHTML = error(nutritionErrors(p)[1])
         },
         'number',
       ) +
       '<div id="limitError">' +
       error(l) +
       '</div>'
     : ''
 }</div>`
}
function splitText(r) {
  return r.split === 'Weekly'
    ? r.days.map((i) => days[i]).join(', ') || 'No days'
    : 'Every ' + r.interval + ' days'
}
function scheduleUI(sc, s, planning = false) {
  const edit = (work, i) => rowEditor(sc, s, planning, work, i)
  return list(
    [sc.rows, sc.work],
    (a, j) =>
      subtitle(j ? 'Workouts' : 'Meals · ' + a.length + ' per day') +
      list(a, (r, i) =>
        line(
          (r.type || 'Workout') + ' · ' + r.time,
          j ? splitText(r) : r.tags.map(tag).join(' ') || 'Every day',
          () => edit(j, i),
        ),
      ) +
      btn(plus + (j ? 'Add workout' : 'Add meal'), () => edit(j, a.length)),
  )
}
function rowEditor(sc, s, planning, work, i) {
  const a = work ? sc.work : sc.rows,
    r = clone(a[i] || (work ? defaultSchedule.work[0] : { type: 'Snack', time: '15:00', tags: [] }))
  function save(remove) {
    const apply = () => {
      if (remove) {
        a.splice(i, 1)
        if (planning && !work) {
          dropRow(s.c, i)
          s.k = null
        }
      } else a[i] = r
      s.changed?.()
      paint()
    }
    if (remove && planning && !work && held(s.c).some((k) => k % 10 === i))
      return confirmAction(
        'Remove ' + r.type + '?',
        'Its pins will be removed and batch servings returned to leftovers.',
        'Remove meal',
        apply,
      )
    apply()
  }
  function show() {
    pop(
      work ? 'Workout' : 'Meal',
      field('Time', r.time, (v) => (r.time = v), 'time') +
        (work
          ? select('Split', ['Weekly', 'Recurring'], r.split, (v) => {
              r.split = v
              show()
            }) +
            (r.split === 'Weekly'
              ? '<div class="wrap">' +
                list(days, (t, i) =>
                  chip(t, r.days.includes(i), () => {
                    toggle(r.days, i)
                    show()
                  }),
                ) +
                '</div>'
              : select(
                  'Repeat every (days)',
                  range(7).map((i) => String(i + 1)),
                  String(r.interval),
                  (v) => (r.interval = +v),
                ))
          : select('Meal type', roles, r.type, (v) => (r.type = v)) +
            (planning
              ? hint('Every day, required tags must match. Preferred tags help choose among recipes.') +
                list(classes, (c) =>
                  expand(
                    esc(c.name) + (c.soft ? ' · Preferred' : ' · Required'),
                    '<div class="wrap">' +
                      list(c.tags, (t) =>
                        chip(tag(t), r.tags.includes(t), () => {
                          toggle(r.tags, t)
                          show()
                        }),
                      ) +
                      '</div>',
                    c.tags.some((t) => r.tags.includes(t)),
                  ),
                )
              : '')) +
        primary('Done', () => save(false)) +
        (a[i] ? btn('Remove ' + (work ? 'workout' : 'meal'), () => save(true), 'link full') : ''),
    )
  }
  show()
}
