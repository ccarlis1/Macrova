const scenes = {}
const scene = (name, fn) => (scenes[name] = fn)
const firstRun = (step = 0, p = blank()) => root(onboard, { p, step, answered: {}, skip: {} })
scene('Plan · Today', () => root(home))
scene('First run · Welcome', () => {
  const saved = snapshot()
  const reload = performance.getEntriesByType('navigation')[0]?.type === 'reload'
  if (reload && saved?.done) return root(home)
  if (reload && saved?.step) return root(onboard, { ...saved, resume: saved.step, step: 0 })
  firstRun()
})
steps
  .slice(1)
  .forEach((name, i) =>
    scene('First run · ' + name, () => firstRun(i + 1, i >= 4 ? clone(profile) : blank())),
  )
scene('First run · Resume', () => {
  const s = snapshot()
  if (s?.done) return root(home)
  root(onboard, { p: blank(), answered: {}, skip: {}, ...s, resume: s?.step, step: 0 })
})
scene('Plan · Cooked', () => {
  cooked = [0]
  root(home)
})
scene('Plan · Reheat', () => {
  day = 1
  root(home)
})
scene('Plan · Pinned', () => {
  day = 4
  root(home)
})
scene('Plan · Offline', () => {
  offline = true
  root(home)
})
scene('Plan · AI result', () => {
  added = 'Fried rice'
  root(home)
})
scene('Plan · No recipes', () => {
  clearSample()
  root(home)
})
scene('Plan · No plan yet', () => {
  meals = []
  root(home)
  setup()
})
scene('Plan · Partial', () => {
  day = 2
  problem = 'target'
  meals[2][2] = null
  root(home)
})
for (const [i, name] of [
  'target',
  'macros',
  'limit',
  'empty',
  'exclusions',
  'variety',
  'tag',
  'pin',
  'batch',
  'micro',
  'budget',
].entries()) {
  scene(
    'Problem · ' +
      [
        'Targets',
        'Macro split',
        'Limit',
        'No recipes',
        'Exclusions',
        'Variety',
        'Missing tag',
        'Pin',
        'Batch',
        'Micronutrients',
        'Attempts',
      ][i],
    () => {
      day = name === 'batch' ? 3 : name === 'pin' ? 4 : name === 'tag' ? 5 : 2
      problem = name
      if (name === 'micro') {
        day = 0
        profile.goals[14] = 18
        profile.required[14] = true
      }
      if (name === 'limit') {
        profile.limitOn = true
        profile.limit = 1900
      }
      if (name === 'target') {
        profile.nutrition = [2160, 190, 215, 60]
        targets = profile.nutrition.slice()
      }
      if (name === 'tag') {
        pool = pool.filter((id) => !recipes[id].tags.includes('quick'))
        meals[5][0] = null
      }
      if (name === 'exclusions') {
        profile.restrictions = ['Milk', 'Egg']
        meals[2][0] = null
      }
      if (name === 'macros') targets = profile.nutrition = [1800, 250, 0, 100]
      if (name === 'empty') clearSample()
      if (name === 'target' || name === 'empty') meals = plan.map(() => [null, null, null])
      problem = name
      root(home)
    },
  )
}
scene('Setup · Commitments', () => {
  root(home)
  setup(true)
})
scene('Setup · Empty grid', () => {
  config = base()
  root(home)
  setup(true)
})
scene('Setup · New batch', () => {
  root(home)
  setup(true)
  batchPage(cur)
})
scene('Setup · No batch recipes', () => {
  recipes.forEach((r) => (r.n = 1))
  config = base()
  root(home)
  setup(true)
})
scene('Setup · No target', () => {
  profile = blank()
  targets = [0, 0, 0, 0]
  root(home)
  setup()
})
scene('Setup · Invalid macros', () => {
  profile.nutrition = [1800, 250, 0, 100]
  root(home)
  setup()
})
scene('Setup · Empty pool', () => {
  pool = []
  root(home)
  setup()
})
scene('Setup · AI ready', () => {
  keys.ai = true
  root(home)
  setup()
})
scene('Recipe pool', () => {
  root(home)
  setup()
  push(poolPage)
})
scene('Recipes · Library', () => root(library))
scene('Recipes · No favorites', () => {
  recipes.forEach((r) => (r.fav = false))
  root(library)
})
scene('Recipes · Empty', () => {
  clearSample()
  root(library)
})
scene('Recipes · Offline', () => {
  offline = true
  root(library)
})
scene('Recipes · Starter pack', () => {
  clearSample()
  root(library)
  pack()
})
scene('Recipes · Partly imported', () => {
  recipes[3].deleted = true
  root(library)
  pack()
})
scene('Recipe · Photo', () => {
  root(library)
  push(detail, { r: recipes[3] })
})
scene('Recipe · Turkey chili', () => {
  root(library)
  push(detail, { r: recipes[4] })
})
scene('Builder · New', () => {
  root(library)
  editRecipe()
})
scene('Builder · Turkey chili', () => {
  root(library)
  push(detail, { r: recipes[4] })
  editRecipe(recipes[4])
})
scene('Builder · Unknown unit', () => {
  root(library)
  editRecipe(recipes[10])
})
scene('Builder · No USDA key', () => {
  keys.usda = false
  root(library)
  editRecipe()
})
scene('Ingredients', () => root(library, { tab: 1 }))
scene('Ingredients · Empty', () => {
  custom.length = 0
  root(library, { tab: 1 })
})
scene('Ingredients · AI ready', () => {
  keys.ai = true
  root(library, { tab: 1 })
})
scene('Ingredients · Long list', () => {
  custom.push(...recent.map((r) => ({ ...r, name: 'My ' + r.name })))
  root(library)
  editRecipe()
  searchFood((i) => {
    cur.r.list.push(clone(i))
    paint()
  }, 2)
})
scene('Tags', () => root(library, { tab: 2 }))
scene('Profile', () => root(profilePage))
titles.forEach((t, i) =>
  scene('Profile · ' + t, () => {
    root(profilePage)
    editProfile(i)
  }),
)
scene('Profile · Defaults failed', () => {
  root(profilePage)
  editProfile(2)
  cur.failed = true
  cur.p.goals = []
  paint()
})
scene('Profile · Not set', () => {
  profile = blank()
  keys.usda = false
  root(profilePage)
})
scene('Plan · Ended', () => {
  day = 6
  root(home, { ended: true })
})
scene('Setup · Full day', () => {
  config.pins[0] = 0
  config.pins[2] = 8
  root(home)
  setup(true, 1)
})
scene('Setup · Batch outside pool', () => {
  pool = pool.filter((id) => id !== 4)
  root(home)
  setup(true)
  batchPage(cur)
})
scene('Setup · Short plan', () => {
  config = base()
  config.duration = 3
  root(home)
  setup(true)
})
scene('Settings · No keys', () => {
  keys.usda = false
  root(profilePage)
  editProfile(4)
})
scene('Profile · No schedule defaults', () => {
  profile.scheduleSkipped = true
  root(profilePage)
})
scene('Profile · Custom schedule', () => {
  profile.schedule.rows.push({ type: 'Snack', time: '20:30', tags: [] })
  root(profilePage)
  editProfile(3)
})
scene('Plan · Meal detail', () => {
  root(home)
  push(detail, { r: recipes[4], k: 1 })
})
scene('Builder · Tag suggestions', () => {
  root(library)
  editRecipe(recipes[4])
  $('#tagInput').focus()
})
scene('Builder · Lookup', () => {
  root(library)
  editRecipe()
  $('#addFood').click()
})
scene('First run · Height wheel', () => {
  firstRun(1)
  heightPicker(cur)
})
scene('First run · Recommended split', () => firstRun(3, clone(profile)))
scene('First run · Partly answered', () => {
  firstRun(5, { ...blank(), height: '5′ 8″' })
  cur.skip = { 2: true, 3: true, 4: true }
  cur.answered = { 1: true }
  paint()
})
scene('Profile · Custom split', () => {
  profile.custom = true
  profile.nutrition = targets = [2160, 136, 269, 60]
  root(profilePage)
  editProfile(0)
})
scene('Profile · Limit on', () => {
  profile.limitOn = true
  profile.limit = 1900
  root(profilePage)
  editProfile(0)
})
scene('Profile · Unrecognised food', () => {
  profile.restrictions = ['Milk', 'Peanut', 'cilantrro']
  root(profilePage)
  editProfile(1)
})
scene('Profile · Edited goals', () => {
  profile.goals[2] = 800
  profile.editedGoals[2] = true
  root(profilePage)
  editProfile(2)
  $('details').open = true
  $('details').scrollIntoView()
})
scene('Setup · Tagged meal', () => {
  root(home)
  setup()
  cur.c.schedule.rows[0].tags = ['quick', 'pre-workout']
  rowEditor(cur.c.schedule, cur, true, false, 0)
})
scene('Setup · Recurring workout', () => {
  root(home)
  setup()
  cur.c.schedule.work[0].split = 'Recurring'
  rowEditor(cur.c.schedule, cur, true, true, 0)
})
scene('Setup · Place leftovers', () => {
  root(home)
  setup(true)
  batchPage(cur, cur.c.batches[0])
})
scene('Recipe pool · Filtered', () => {
  root(home)
  setup()
  push(poolPage, { f: { roles: [], tags: ['Mexican', 'Italian'] } })
})
scene('Recipe · Needs sync', () => {
  root(library)
  push(detail, { r: recipes[11] })
})
scene('Recipe · Whole recipe', () => {
  root(library)
  push(detail, { r: recipes[4], whole: true })
})
scene('Builder · Expanded nutrition', () => {
  root(library)
  editRecipe(recipes[4])
  cur.expanded = true
  paint()
})
scene('Ingredients · AI results', () => {
  keys.ai = true
  root(library, { tab: 1, query: 'Quinoa, orchard mix, spinach', result: true })
})
scene('Plan · Goals met', () => {
  profile.goals[2] = 500
  profile.goals[3] = 10
  profile.goals[18] = 2600
  root(home)
})
scene('Plan · Several shortfalls', () => {
  profile.goals[0] = 1300
  profile.goals[1] = 145
  profile.goals[12] = 1400
  profile.goals[sodium] = 1000
  root(home)
  main.querySelectorAll('details')[1].open = true
  main.querySelectorAll('details')[1].scrollIntoView()
})
scene('Setup · Required iron', () => {
  profile.required[14] = true
  root(home)
  setup()
  main.querySelector('#commit').nextElementSibling.scrollIntoView()
})
scene('Profile · Above upper limit', () => {
  root(profilePage)
  editProfile(2)
  cur.p.goals[14] = 46
  cur.p.required[14] = true
  paint()
  showGoal(14)
})
scene('Profile · Pregnancy defaults', () => {
  profile.group = groups[3]
  profile.goals = groupGoals[3].slice()
  root(profilePage)
  editProfile(2)
})
const entries = Object.keys(scenes)
let index = +location.hash.slice(1) || 0
if (!entries[index]) index = 0
$('aside').innerHTML =
  `<label>Prototype<select aria-label="Preview scenario">${list(entries, (t, i) => `<option value="${i}" ${i === index ? 'selected' : ''}>${esc(t)}</option>`)}</select></label><button aria-label="Reset scenario" id="reset">↻</button>`
$('#reset').onclick = () => {
  if (index === 1)
    try {
      localStorage.removeItem('macrovaStudy')
    } catch {}
  location.reload()
}
$('aside select').onchange = (e) => {
  if (e.target.value === '1')
    try {
      localStorage.removeItem('macrovaStudy')
    } catch {}
  location.hash = e.target.value
  location.reload()
}
scenes[entries[index]]()
