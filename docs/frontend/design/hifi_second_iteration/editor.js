const custom = [
  ingredient('House granola', 100, [12, 65, 15]),
  ingredient('Garden salsa', 100, [1, 7, 0]),
]
const recent = [
  ingredient('Spinach', 100, [3, 4, 0.4]),
  ...recipes[4].list.map((i) => ({ ...i, q: 100 })),
  ingredient('Eggs', 100, [13, 1, 10]),
]
const usda = [
  ingredient('Quinoa, cooked', 100, [4, 21, 2]),
  ingredient('Quinoa, dry', 100, [14, 64, 6]),
  ingredient('Chicken breast', 100, [31, 0, 4]),
  ingredient('Apple', 100, [0, 14, 0]),
  ingredient('Banana', 100, [1, 23, 0]),
  ...recent,
]
function ingredientsPage(s) {
  return (
    btn(plus + ' Custom ingredient', () => customForm()) +
    box(
      (keys.ai
        ? subtitle('AI match') +
          field('Ingredient names', s.query || '', (v) => (s.query = v)) +
          btn('Find matches', () => {
            s.result = true
            paint()
          }) +
          (s.result
            ? list(
                (s.query || '')
                  .split(',')
                  .map((t) => t.trim())
                  .filter(Boolean),
                (t) =>
                  hint(
                    esc(t) +
                      ' → ' +
                      (usda.find((i) => i.name.toLowerCase().includes(t.trim().toLowerCase()))?.name ||
                        'No matching entry. Try a simpler ingredient name.'),
                  ),
              )
            : '')
        : ai('AI match', true)) + hint('Find ingredient entries by name.'),
    ) +
    subtitle('Custom ingredients') +
    (custom.length
      ? list(custom, (i) => line(esc(i.name), per100(i), () => customForm(i)))
      : hint('No custom ingredients yet.'))
  )
}
const per100 = (i) =>
  i.macros.map((x, j) => +Number(x).toFixed(1) + 'g ' + ['P', 'C', 'F'][j]).join(' · ') + ' per 100 g'
function customForm(orig, done, q = '', resume) {
  const i = clone(orig || ingredient(q, 100, ['', '', '']))
  i.goals ??= []
  push((s) =>
    screen(
      bar('Custom ingredient', '', () => {
        back()
        resume?.()
      }),
      field('Name', i.name, (x) => (i.name = x)) +
        error(s.check && !i.name.trim() && 'Enter a name.') +
        subtitle('Per 100 g') +
        list(
          ['Protein', 'Carbs', 'Fat'],
          (t, j) =>
            field(t + ' (g)', i.macros[j], (x) => (i.macros[j] = x), 'number') +
            error(s.check && (i.macros[j] === '' || i.macros[j] < 0) && 'Enter zero or more.'),
        ) +
        subtitle('Unit conversions') +
        field('1 cup (g)', i.cup, (x) => (i.cup = x), 'number') +
        error(s.check && i.cup && +i.cup <= 0 && 'Enter a positive weight or leave this blank.') +
        expand('Micronutrients', goalFields(i.goals)),
      foot(
        primary('Save ingredient', () => {
          if (!i.name.trim() || (i.cup && +i.cup <= 0) || i.macros.some((v) => v === '' || +v < 0)) {
            s.check = true
            paint()
            $('section').scrollTop = 0
            return
          }
          if (orig) Object.assign(orig, i)
          else custom.push(i)
          back()
          done?.(i)
        }),
      ),
    ),
  )
}
function searchFood(done, tab = 0) {
  let q = '',
    state = ''
  function results() {
    let found = (
      state === 'done' ? usda : tab === 1 ? recent : tab === 2 ? custom : [...recent, ...custom]
    ).filter((i) => i.name.toLowerCase().includes(q.toLowerCase()))
    const create = () => customForm(null, done, q, show)
    if (state === 'wait') return hint('Searching USDA…')
    if (state === 'key')
      return (
        hint('Add a USDA key to search more ingredients.') +
        btn('Settings', () =>
          editProfile(4, () => {
            state = ''
            show()
          }),
        )
      )
    return (
      (tab === 2 ? btn(plus + ' Create custom ingredient', create) : '') +
      list(found, (i) =>
        line(esc(i.name) + ' · ' + (custom.includes(i) ? 'Custom' : 'USDA'), per100(i), () => {
          if (!recent.includes(i) && !custom.includes(i)) recent.unshift(i)
          dialog.close()
          done(i)
        }),
      ) +
      (!found.length ? hint(state === 'done' ? 'No USDA results.' : 'No local matches.') : '') +
      (tab === 2
        ? ''
        : btn(
            'Create custom ingredient',
            create,
            state === 'done' && !found.length ? 'primary full' : 'link compact',
          ))
    )
  }
  function show() {
    function update() {
      if (dialog.open && $('#results')) $('#results').innerHTML = results()
    }
    function submit() {
      if (tab) return
      state = keys.usda ? 'wait' : 'key'
      update()
      if (keys.usda)
        setTimeout(() => {
          if (state === 'wait') {
            state = 'done'
            update()
          }
        }, 500)
    }
    pop(
      'Add ingredient',
      tabs(['All', 'Recent', 'Custom'], tab, (j) => {
        tab = j
        q = state = ''
        show()
      }) +
        `<div class="row"><input placeholder="Search ingredients" value="${esc(q)}" data-input="${action(
          (v) => {
            q = v
            state = ''
            update()
          },
        )}" data-keydown="${action((v, el, e) => {
          if (e.key === 'Enter') submit()
        })}">${tab ? '' : btn(icon('enter'), submit, 'primary icon', 'aria-label="Search USDA"')}</div><div id="results">${results()}</div>`,
    )
  }
  show()
}
function editRecipe(old, copy = false) {
  const r = clone(
    old || {
      name: '',
      mins: '',
      n: 1,
      roles: [],
      tags: [],
      list: [],
      steps: [''],
      photo: '',
      id: recipes.length,
    },
  )
  if (copy) {
    r.name += ' (copy)'
    r.fav = false
    r.id = recipes.length
    old = null
  }
  push(builder, { r, old, initial: JSON.stringify({ ...r, v: null }) })
}
function builder(s) {
  const { r, old } = s
  function calculate() {
    const [p, c, f] = [0, 1, 2].map(
      (j) =>
        r.list.reduce((a, i) => (i.unmatched ? a : a + (i.q * i.grams * i.macros[j]) / 100), 0) /
        Math.max(1, r.n),
    )
    r.v = [4 * p + 4 * c + 9 * f, p, c, f]
  }
  function nutrition() {
    calculate()
    const m = s.whole ? r.n : 1
    return (
      '<div class="row">' +
      btn(
        (s.whole ? 'Whole recipe' : 'Per serving') + ' ⇄',
        () => {
          s.whole = !s.whole
          update()
        },
        'compact',
      ) +
      btn(
        'Micronutrients ' + icon(s.expanded ? 'down' : 'up'),
        () => {
          s.expanded = !s.expanded
          update()
        },
        'compact',
      ) +
      '</div>' +
      stats(
        r.v.map((v) => v * m),
        0,
      ) +
      (s.expanded ? micro(r.v[0], 0, m) : '')
    )
  }
  function update() {
    $('footer').innerHTML = nutrition()
  }
  function save() {
    calculate()
    if (
      !r.name.trim() ||
      !r.list.length ||
      r.list.some((i) => !i.name || i.unmatched || i.q <= 0) ||
      !(r.n >= 1 && Number.isInteger(+r.n))
    ) {
      s.validate = true
      paint()
      $('.error')?.scrollIntoView({ block: 'center' })
      return
    }
    r.n = +r.n
    r.steps = r.steps.filter((t) => t.trim())
    if (old) {
      const changed = config.batches.filter((b) => b.id === old.id && b.n !== r.n)
      if (changed.length && !s.confirmed) {
        return confirmAction(
          'Change batch servings?',
          'Batches of ' +
            esc(old.name) +
            ' will also change. ' +
            (r.n < 2
              ? 'The batches will be cancelled.'
              : 'Servings beyond ' + r.n + ' will be removed.'),
          'Update batches',
          () => {
            s.confirmed = true
            save()
          },
        )
      }
      for (const b of changed) {
        b.n = r.n
        b.slots = b.slots.slice(0, r.n)
      }
      config.batches = config.batches.filter((b) => b.n >= 2)
      const previouslyBlocked = blocked(old)
      Object.assign(old, r)
      if (!blocked(r) && previouslyBlocked && !pool.includes(r.id)) pool.push(r.id)
      if (blocked(r)) pool = pool.filter((id) => id !== r.id)
      if (stack.at(-1)?.k != null) stack.pop()
      back()
    } else {
      recipes.push(r)
      if (!blocked(r)) pool.push(r.id)
      root(library, { highlight: r.id })
    }
  }
  function discard(clear = false) {
    const go = () => {
      if (clear) {
        back()
        editRecipe()
      } else back()
    }
    if (JSON.stringify({ ...r, v: null }) === s.initial) return go()
    confirmAction(
      clear ? 'Clear recipe?' : 'Discard changes?',
      'Your edits will be lost.',
      clear ? 'Clear recipe' : 'Discard changes',
      go,
    )
  }
  const add = (i) => {
    r.list.push(clone(i))
    paint()
    $('#addFood').scrollIntoView({ block: 'center' })
  }
  function row(i, j) {
    function rename(v) {
      const source = [...custom, ...recent, ...usda, ...recipes.flatMap((x) => x.list)].find(
        (x) => x.name.toLowerCase() === v.trim().toLowerCase(),
      )
      i.name = v
      i.unmatched = !source
      if (source) {
        i.macros = source.macros.slice()
        i.cup = source.cup
        if (i.unit === 'cup') i.grams = source.cup || null
      }
      update()
      document.getElementById('match' + j).innerHTML = matchError()
    }
    function matchError() {
      return i.unmatched
        ? error('No ingredient match. Excluded from totals.') +
            btn('Find ingredient', () =>
              searchFood((item) => {
                r.list[j] = clone(item)
                paint()
              }),
            )
        : ''
    }
    return (
      `<div class="item"><input aria-label="Ingredient" value="${esc(i.name)}" data-input="${action(rename)}"><input type="number" aria-label="Quantity" value="${i.q}" data-input="${action(
        (v) => {
          i.q = v
          update()
        },
      )}"><select aria-label="Unit" data-change="${action((v) => {
        i.q = 1
        i.unit = v
        i.grams = { g: 1, oz: 28.35, kg: 1000, cup: i.cup || null }[v]
        paint()
      })}">${list(['g', 'oz', 'kg', 'cup'], (u) => `<option ${i.unit === u ? 'selected' : ''}>${u}</option>`)}</select>${linkIcon(
        'trash',
        'Remove ingredient',
        () => {
          r.list.splice(j, 1)
          paint()
        },
      )}</div><div id="match${j}">${matchError()}</div>` +
      error(s.validate && (!i.name || i.q <= 0) && 'Enter an ingredient and a positive quantity.') +
      (!i.grams
        ? box(
            error(
              'Macrova counts nutrition by weight and doesn’t know what 1 cup of ' +
                esc(i.name.toLowerCase()) +
                ' weighs. Excluded from totals.',
            ) +
              field(
                '1 cup ≈ grams',
                i.estimate ?? (/spinach/i.test(i.name) ? 30 : 120),
                (v) => (i.estimate = v),
                'number',
              ) +
              btn('Accept estimate', () => {
                const g = +(i.estimate ?? (/spinach/i.test(i.name) ? 30 : 120))
                if (g > 0) {
                  i.grams = i.cup = g
                  paint()
                }
              }),
          )
        : i.unit === 'cup'
          ? hint('1 cup ≈ ' + i.grams + ' g')
          : '')
    )
  }
  function addTag(t) {
    t = t.trim()
    if (!t) return
    const match = classes.flatMap((c) => c.tags).find((x) => x.toLowerCase() === t.toLowerCase())
    if (!match)
      return pop(
        'Choose a class for ' + esc(t),
        list(classes, (c) =>
          btn(`<i class="dot" style="background:${c.color}"></i>` + esc(c.name), () => {
            c.tags.push(t)
            addTag(t)
          }),
        ),
      )
    if (!r.tags.includes(match)) r.tags.push(match)
    paint()
  }
  function suggest(q) {
    $('#suggest').innerHTML = wrap(
      list(
        classes
          .flatMap((c) => c.tags)
          .filter((t) => !r.tags.includes(t) && t.toLowerCase().includes(q.toLowerCase())),
        (t) => btn(tag(t), () => addTag(t)),
      ) + (q ? btn(plus + esc(q), () => addTag(q)) : ''),
    )
  }
  s.after = () => {
    $('#tagInput').onfocus = (e) => suggest(e.target.value)
  }
  function next(j) {
    r.steps.splice(j + 1, 0, '')
    paint()
    main.querySelectorAll('textarea')[j + 1].focus()
  }
  const upload = () => $('#upload').click()
  return screen(
    `<header>${linkIcon('x', 'Close', () => discard())}<h2>Recipe builder</h2>${btn('Save', save, 'primary')}</header>`,
    field('Name', r.name, (v) => (r.name = v), 'text', 'id="name"') +
      error(s.validate && !r.name.trim() && 'Enter a recipe name.') +
      `<input id="upload" hidden type="file" accept="image/*" data-change="${action((v, el) => {
        if (el.files.length) {
          r.photo = URL.createObjectURL(el.files[0])
          paint()
        }
      })}">` +
      (r.photo
        ? `<img class="hero" src="${esc(r.photo)}" alt="">` +
          wrap(
            btn('Replace photo', upload) +
              btn('Remove photo', () => {
                r.photo = ''
                paint()
              }),
          )
        : btn(
            art(r.id) + icon('camera') + 'Add photo <small>(optional)</small>',
            upload,
            'photo full',
          )) +
      `<div class="row title"><h2>Ingredients</h2><small>${r.list.length} ${r.list.length === 1 ? 'item' : 'items'}</small></div>` +
      error(s.validate && !r.list.length && 'Add at least one ingredient.') +
      list(r.list, row) +
      btn(plus + ' Add ingredient', () => searchFood(add), 'link', 'id="addFood"') +
      subtitle('Details') +
      '<div class="pair">' +
      field('Cooking time (min)', r.mins, (v) => (r.mins = v), 'number') +
      field(
        'Servings',
        r.n,
        (v) => {
          r.n = v
          $('#prep').textContent = v >= 2 ? 'This recipe can be meal-prepped.' : ''
          update()
        },
        'number',
      ) +
      '</div>' +
      error(s.validate && !(r.n >= 1 && Number.isInteger(+r.n)) && 'Enter a whole number of servings.') +
      `<p id="prep">${r.n >= 2 ? 'This recipe can be meal-prepped.' : ''}</p>` +
      subtitle('Meal role') +
      hint('Choose none to let this recipe fill any slot.') +
      wrap(
        list(roles, (t) =>
          chip(t, r.roles.includes(t), () => {
            toggle(r.roles, t)
            paint()
          }),
        ),
      ) +
      subtitle('Tags') +
      wrap(
        list(r.tags, (t) =>
          btn(tag(t) + ' ×', () => {
            toggle(r.tags, t)
            paint()
          }),
        ),
      ) +
      `<input placeholder="Add a tag" id="tagInput" data-input="${action(suggest)}" data-keydown="${action(
        (v, el, e) => {
          if (e.key === 'Enter') addTag(v)
        },
      )}"><div id="suggest"></div>` +
      subtitle('Nutrition') +
      btn('View micronutrients', () => {
        s.expanded = true
        update()
      }) +
      subtitle('Instructions') +
      list(
        r.steps,
        (t, j) =>
          `<div class="row"><textarea rows="2" placeholder="Step ${j + 1}" data-input="${action((v) => (r.steps[j] = v))}">${esc(t)}</textarea>${linkIcon('enter', 'Next step', () => next(j))}</div>`,
      ) +
      (!r.steps.length ? btn('Add step', () => next(-1)) : '') +
      ai('Generate a recipe') +
      btn(old ? 'Discard changes' : 'Clear recipe', () => discard(!old)),
    foot(nutrition()),
    'builder',
  )
}
