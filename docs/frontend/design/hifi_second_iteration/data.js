const names = [
  'Greek yogurt protein bowl',
  'Oatmeal',
  'Shakshuka',
  'Pancakes',
  'Turkey chili',
  'Lentil curry',
  'Dense bean salad',
  'Tuna poke bowl',
  'Fried rice',
  'Bolognese',
]
const values = [
  [508, 38, 62, 12],
  [550, 28, 78, 14],
  [554, 36, 62, 18],
  [598, 34, 84, 14],
  [700, 42, 88, 20],
  [798, 46, 104, 22],
  [672, 42, 90, 16],
  [772, 46, 102, 20],
  [906, 44, 124, 26],
  [842, 48, 104, 26],
]
const days = ['Wed', 'Thu', 'Fri', 'Sat', 'Sun', 'Mon', 'Tue'],
  date = (d) => days[d] + ' ' + (16 + d) + ' Dec'
const slots = ['Breakfast', 'Lunch', 'Dinner'],
  times = ['8:00', '12:30', '19:00']
const plan = [
  [0, 4, 8],
  [1, 4, 5],
  [2, 7, 5],
  [0, 4, 9],
  [3, 6, 8],
  [1, 7, 9],
  [2, 6, 8],
]
let targets = [2160, 126, 279, 60],
  fmt = (n) => Math.round(n).toLocaleString('en-US')
const sum = (ids) => targets.map((_, i) => ids.reduce((s, id) => s + values[id][i], 0))
const batches = [
  { id: 4, color: 'peach', n: 4, slots: [1, 4, 10], cook: 0 },
  { id: 5, color: 'mint', n: 6, slots: [5, 8], cook: 1 },
]
const nutrients =
  'Vitamin A,Vitamin C,Vitamin D,Vitamin E,Vitamin K,B1 Thiamine,B2 Riboflavin,B3 Niacin,B5 Pantothenic acid,B6 Pyridoxine,B12 Cobalamin,Folate,Calcium,Copper,Iron,Magnesium,Manganese,Phosphorus,Potassium,Sodium,Zinc,Selenium,Fiber,Omega-3,Omega-6'.split(
    ',',
  )
// Local snapshots of data/reference, in groups and nutrients display order.
// Pregnancy and lactation omit vitamin E per default_micronutrient_goals.
const groupGoals = [
  [],
  [
    900, 90, 600, 15, 120, 1.2, 1.3, 16, 5, 1.3, 2.4, 400, 1000, 0.9, 8, 400, 2.3, 700, 3400, 1500, 11,
    55, 38, 1.6, 17,
  ],
  [
    700, 75, 600, 15, 90, 1.1, 1.1, 14, 5, 1.3, 2.4, 400, 1000, 0.9, 18, 310, 1.8, 700, 2600, 1500, 8,
    55, 25, 1.1, 12,
  ],
  [
    770,
    85,
    600,
    '',
    90,
    1.4,
    1.4,
    18,
    6,
    1.9,
    2.6,
    600,
    1000,
    1.0,
    27,
    350,
    2.0,
    700,
    2900,
    1500,
    11,
    60,
    28,
    1.4,
    13,
  ],
  [
    1300,
    120,
    600,
    '',
    90,
    1.4,
    1.6,
    17,
    7,
    2.0,
    2.8,
    500,
    1000,
    1.3,
    9,
    310,
    2.6,
    700,
    2800,
    1500,
    12,
    70,
    29,
    1.3,
    13,
  ],
]
// Only phosphorus differs between the four groups.
const limits = {
  0: 3000,
  1: 2000,
  2: 4000,
  3: 1000,
  9: 100,
  11: 1000,
  12: 2500,
  13: 10,
  14: 45,
  16: 11,
  17: 4000,
  20: 40,
  21: 400,
}
const groupLimits = [{}, limits, limits, { ...limits, 17: 3500 }, limits]
const goals = groupGoals[1]
const sodium = 19
const ingredients = [
  ['Ground turkey', 500, 'g', 100, 0, 50],
  ['Kidney beans', 480, 'g', 40, 108, 2],
  ['Diced tomatoes', 400, 'g', 4, 16, 0],
  ['Brown rice', 280, 'g', 22, 218, 8],
  ['Onion', 100, 'g', 2, 10, 0],
  ['Olive oil', 20, 'g', 0, 0, 20],
]

const clone = structuredClone
const roles = [...slots, 'Snack']
const classes = [
  ['Cuisine', '#bc501b', 'Italian Indian Mexican Chinese Japanese'],
  ['Diet', '#4168be', 'Vegetarian Vegan Gluten-free Dairy-free'],
  ['Cost level', '#91660a', '$ $$ $$$'],
  ['Speed', '#178066', 'quick'],
  ['Focus', '#b82b77', 'high-protein'],
  ['Pre-workout', '#8551bd', 'pre-workout'],
].map(([name, color, t], i) => ({ name, color, tags: t.split(' '), soft: i === 5 }))
const titles = [
  'Nutrition targets',
  'Allergies & dietary flags',
  'Demographics & micronutrients',
  'Schedule defaults',
  'Settings',
]
const defaultSchedule = {
  rows: slots.map((type, i) => ({ type, time: times[i].padStart(5, '0'), tags: [] })),
  work: [{ time: '17:30', split: 'Weekly', days: [0, 2, 5], interval: 2 }],
}
const blank = () => ({
  name: '',
  weight: '',
  height: '',
  group: 'Not set',
  nutrition: ['', '', '', ''],
  limit: '',
  restrictions: [],
  schedule: clone(defaultSchedule),
  goals: [],
  required: [],
  editedGoals: [],
})
let profile = {
  ...blank(),
  weight: 180,
  group: 'Adult male (19–50)',
  nutrition: targets.slice(),
  goals: goals.slice(),
}
const base = () => ({
  duration: 7,
  schedule: clone(profile.schedule),
  pins: {},
  req: {},
  batches: [],
  mode: 'Standard',
})
let config = {
  ...base(),
  pins: { 40: 3 },
  req: { 50: 'quick' },
  batches: batches.map((b) => ({ ...b, slots: b.slots.map((k) => 10 * Math.floor(k / 3) + (k % 3)) })),
}
const tagsById = [
  'quick pre-workout',
  'quick $',
  'Vegetarian $',
  '$',
  'Mexican high-protein $',
  'Indian Vegetarian $',
  'quick $',
  'Japanese $$$',
  'Chinese $',
  'Italian $$',
  '',
  '',
]
const dishes = [
  ['Greek yogurt 250,Berries 100,Granola 60', 'Spoon yogurt into a bowl.|Top with berries and granola.'],
  ['Oats 90,Milk 250,Almonds 15', 'Simmer oats in milk until soft.|Top with chopped almonds.'],
  [
    'Eggs 200,Tomatoes 500,Feta 80,Bread 200',
    'Simmer chopped tomatoes in a skillet.|Crack eggs into wells and cook until set.|Finish with feta and serve with bread.',
  ],
  [
    'Flour 180,Milk 250,Eggs 100,Butter 20',
    'Whisk flour, milk and eggs.|Melt butter in a pan and cook the pancakes on both sides.',
  ],
  [
    '',
    'Cook the rice. Dice the onion.|Soften the onion in oil and brown the turkey.|Stir in the tomatoes and beans. Simmer and serve with rice.',
  ],
  [
    'Red lentils 600,Coconut milk 400,Rice 320,Curry powder 20',
    'Toast the spices and add lentils, water and coconut milk.|Simmer until tender and serve with steamed rice.',
  ],
  [
    'Chickpeas 600,White beans 600,Tomatoes 300,Feta 200,Olive oil 40',
    'Rinse and drain beans.|Fold in chopped tomatoes, feta and olive oil.',
  ],
  [
    'Tuna 160,Rice 120,Avocado 100,Cucumber 80',
    'Steam the rice.|Slice cucumber and avocado. Arrange over rice with tuna.',
  ],
  [
    'Rice 300,Eggs 200,Peas 160,Sesame oil 30',
    'Cook the rice.|Scramble eggs in oil, add peas and stir-fry with rice.',
  ],
  [
    'Pasta 500,Ground beef 600,Tomatoes 600,Onion 160',
    'Brown the beef and onion.|Add tomatoes and simmer. Toss with cooked pasta.',
  ],
  ['Eggs 150,Spinach 30', 'Whisk eggs and fold in spinach.|Cook in a skillet until set.'],
  ['Salmon 160,Tortilla 70,Lettuce 40', 'Grill the salmon.|Wrap with lettuce in the tortilla.'],
]
function ingredient(name, q, macros, unit = 'g') {
  return { name, q, unit, macros, grams: unit === 'cup' ? null : 1 }
}
const recipes = [...names, 'Power omelette', 'Salmon wrap'].map((name, id) => {
  const n = [1, 1, 2, 2, 4, 6, 4, 1, 2, 4, 1, 1][id],
    v = values[id] || [400, 30, 25, 20]
  const parts = dishes[id][0].split(',')
  const list =
    id === 4
      ? ingredients.map(([s, q, u, ...m]) =>
          ingredient(
            s,
            q,
            m.map((x) => (x * 100) / q),
          ),
        )
      : parts.map((part, i) => {
          const [s, q] = part.split(/ (?=\d+$)/)
          if (id === 10 && i === 1) return ingredient(s, 1, [3, 4, 0.4], 'cup')
          return ingredient(
            s,
            +q,
            v.slice(1).map((x) => (x * n * 100) / q / parts.length),
          )
        })
  return {
    id,
    name,
    n,
    v,
    mins: [5, 10, 30, 20, 45, 40, 15, 25, 25, 40, 10, 15][id],
    fav: [2, 4].includes(id),
    tags: tagsById[id].split(' ').filter(Boolean),
    roles: ['03', '0', '01', '0', '12', '', '12', '12', '12', '12', '0', '1'][id]
      .split('')
      .map((i) => roles[i]),
    steps: dishes[id][1].split('|'),
    list,
    photo: id === 3 ? 'pancakes.jpg' : '',
    unsynced: id === 11,
  }
})
const starter = clone(recipes.slice(0, 10))
let pool = recipes.slice(0, 10).map((r) => r.id),
  meals = clone(plan),
  cooked = [],
  offline = false,
  keys = { ai: false, usda: true },
  problem = '',
  added = '',
  day = 0
const available = () => recipes.filter((r) => !r.deleted)
function blocked(r) {
  const missing = r.list.find((i) => !i.grams)
  return r.unsynced
    ? 'Hasn’t synced yet'
    : missing
      ? 'No known weight for 1 ' + missing.unit + ' of ' + missing.name.toLowerCase()
      : ''
}
const reason = (r) => blocked(r) || (!pool.includes(r.id) ? 'Outside your pool' : '')
const eligible = () => available().filter((r) => !reason(r))
const unit = (i) => (i >= 22 ? 'g' : i === 2 ? 'IU' : [0, 4, 10, 11, 21].includes(i) ? 'mcg' : 'mg')
const macros = (v) =>
  `${fmt(v[0])} kcal &nbsp;·&nbsp; ${fmt(v[1])}g P &nbsp; ${fmt(v[2])}g C &nbsp; ${fmt(v[3])}g F`
const weekday = (k) => Math.floor(k / 10)
const slotName = (k, c) => date(weekday(k)) + ' · ' + c.schedule.rows[k % 10]?.type
const at = (c, k) => c.batches.find((b) => b.slots.includes(k))
const countText = (b) => `${b.slots.length} of ${b.n} planned · ${b.n - b.slots.length} left over`
const total = (ids) => [0, 1, 2, 3].map((i) => ids.reduce((s, id) => s + (recipes[id]?.v[i] || 0), 0))
