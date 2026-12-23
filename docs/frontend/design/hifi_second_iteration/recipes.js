const wrap = (h) => '<div class="wrap">' + h + '</div>'
const title = (t) => '<h1 class="title">' + t + '</h1>'
const dark = (h) => '<div class="dark">' + h + '</div>'
function filters(s, isPool) {
  const f = clone(s.f || { tags: [], roles: [] })
  function show() {
    const check = (t, k) =>
      chip(t, f[k], () => {
        f[k] = !f[k]
        show()
      })
    pop(
      'Filters',
      (isPool
        ? ''
        : wrap(
            check('Favorites', 'fav') +
              check('Meal-prep capable', 'prep') +
              list(roles, (t) =>
                chip(t, f.roles.includes(t), () => {
                  toggle(f.roles, t)
                  show()
                }),
              ),
          )) +
        wrap(
          list([15, 30], (n) =>
            chip('≤ ' + n + ' min', f.time === n, () => {
              f.time = f.time === n ? 0 : n
              show()
            }),
          ),
        ) +
        hint('Match any tag within each class and all selected classes.') +
        warning(f) +
        tagOptions(f.tags, (t) => {
          toggle(f.tags, t)
          show()
        }) +
        primary('Apply filters', () => {
          s.f = f
          paint()
        }) +
        btn('Reset filters', () => {
          delete s.f
          paint()
        }),
    )
  }
  show()
}
const warning = (f) =>
  classes.some((c) => !c.soft && c.tags.some((t) => f?.tags.includes(t)))
    ? hint('Recipes without a matching required tag are left out.')
    : ''
function matches(r, s) {
  const f = s.f
  return (
    r.name.toLowerCase().includes((s.q || '').toLowerCase()) &&
    (!f ||
      ((!f.fav || r.fav) &&
        (!f.prep || r.n > 1) &&
        (!f.time || r.mins <= f.time) &&
        (!f.roles.length || !r.roles.length || f.roles.some((t) => r.roles.includes(t))) &&
        classes.every(
          (c) =>
            !c.tags.some((t) => f.tags.includes(t)) ||
            c.tags.some((t) => f.tags.includes(t) && r.tags.includes(t)),
        )))
  )
}
function collection(s, isPool = false) {
  const filtered = () => available().filter((r) => matches(r, s))
  function cards() {
    const a = filtered(),
      fav = a.find((r) => r.fav)
    const card = (r) =>
      `<div class="recipe ${s.highlight === r.id ? 'chosen' : ''}">${btn(picture(r) + '<div><h3>' + esc(r.name) + '</h3>' + hint(r.roles.join(', ') || 'Any meal') + tagList(r) + hint(macros(r.v)) + (blocked(r) ? error('Can’t be planned · ' + esc(blocked(r))) : '') + '</div>', () => push(detail, { r }), 'read')}${btn(
        r.fav ? '♥' : '♡',
        () => {
          r.fav = !r.fav
          paint()
        },
        'heart',
        `aria-label="Favorite ${esc(r.name)}"`,
      )}</div>`
    if (!a.length) return hint('No recipes match. Try changing your search or filters.')
    if (!isPool)
      return (
        (fav && !s.q && !s.f ? subtitle('Featured') + card(fav) : '') +
        subtitle('All recipes · ' + a.length) +
        list(a, card)
      )
    return (
      '<div class="tiles">' +
      list(a, (r) =>
        btn(
          picture(r) +
            '<strong>' +
            esc(r.name) +
            '</strong>' +
            tagList(r) +
            hint(esc(blocked(r)) || (pool.includes(r.id) ? '✓ Selected' : 'Select')),
          blocked(r)
            ? null
            : () => {
                toggle(pool, r.id)
                paint()
              },
          pool.includes(r.id) ? 'chosen' : '',
        ),
      ) +
      '</div>'
    )
  }
  return `<div class="row"><input type="search" aria-label="Search recipes" placeholder="Search recipes" value="${esc(s.q)}" data-input="${action(
    (v) => {
      s.q = v
      $('#cards').innerHTML = cards()
    },
  )}">${btn(s.f ? 'Filters •' : 'Filters', () => filters(s, isPool))}</div>${warning(s.f)}${
    isPool
      ? `<div class="row">${btn('Select all', () => {
          pool = available()
            .filter((r) => !blocked(r))
            .map((r) => r.id)
          paint()
        })}${btn('Deselect all', () => {
          pool = []
          paint()
        })}</div>`
      : ''
  }<div id="cards">${cards()}</div>`
}
function poolPage(s) {
  return screen(
    bar('Recipe pool'),
    available().length ? collection(s, true) : secondary('Add recipes', () => push(library)),
    foot(primary('Done · ' + eligible().length + ' selected', back)),
  )
}
const imported = (r) => recipes[r.id] && !recipes[r.id].deleted
function pack() {
  const a = starter.filter((r) => !imported(r)).map((r) => r.id)
  push(() =>
    sheet(
      'Starter pack',
      list(starter, (r) =>
        btn(
          (imported(r) ? '✓ ' : a.includes(r.id) ? '☑ ' : '☐ ') +
            r.name +
            (imported(r) ? ' · Already imported' : ''),
          imported(r)
            ? null
            : () => {
                toggle(a, r.id)
                paint()
              },
          'line',
        ),
      ),
      a.length
        ? primary('Import into your library', () => {
            a.forEach((id) => {
              recipes[id] = clone(starter[id])
              if (!pool.includes(id)) pool.push(id)
            })
            back()
          })
        : hint('No new recipes selected.'),
    ),
  )
}
function library(s) {
  s.after = () => {
    if (s.highlight != null) {
      $('.recipe.chosen')?.scrollIntoView({ block: 'center' })
      delete s.highlight
    }
  }
  const newMenu = () =>
    pop(
      'New recipe',
      primary('Build a recipe', () => editRecipe()) +
        ai('Generate a recipe') +
        (starter.every(imported) ? '' : secondary('From the starter pack', pack)),
    )
  return screen(
    appBar(),
    tabs(['Library', 'Ingredients', 'Tags'], s.tab || 0, (i) => {
      s.tab = i
      s.scroll = 0
      paint(false)
    }) +
      (s.tab === 1
        ? ingredientsPage(s)
        : s.tab === 2
          ? tagsPage()
          : `<div class="row title">${btn(plus + ' New recipe', newMenu, 'primary')}${btn('Starter pack', pack)}</div>` +
            (s.undo
              ? box(
                  esc(s.undo.r.name) +
                    ' deleted' +
                    btn('Undo', () => {
                      Object.assign(config, s.undo.config)
                      s.undo.r.deleted = false
                      pool = s.undo.pool
                      delete s.undo
                      paint()
                    }),
                )
              : '') +
            (available().length
              ? collection(s)
              : title('Your library is empty') +
                primary('Start from the starter pack', pack) +
                secondary('Build a recipe', () => editRecipe()))),
    nav(1),
  )
}
function detail(s) {
  const { r, k } = s,
    meal = k != null,
    b = meal && at(config, k),
    cook = b && weekday(k) === b.cook,
    reheat = b && !cook,
    whole = s.whole ?? false,
    m = whole ? r.n : 1
  const affected = config.batches
    .filter((x) => x.id === r.id)
    .map((x) => countText(x) + ' · Cook ' + date(x.cook))
    .concat(
      Object.keys(config.pins)
        .filter((x) => config.pins[x] === r.id)
        .map((x) => 'Pinned ' + slotName(x, config)),
    )
  function remove() {
    confirmAction(
      'Delete ' + esc(r.name) + '?',
      'This removes it from future plans. Pins and batches using it stop working. ' +
        affected.join(', '),
      'Delete',
      () => {
        const undo = { r, config: clone(config), pool: pool.slice() }
        r.deleted = true
        pool = pool.filter((i) => i !== r.id)
        config.batches = config.batches.filter((x) => x.id !== r.id)
        for (const i in config.pins) if (config.pins[i] === r.id) delete config.pins[i]
        stack.at(-1).undo = undo
        stack.at(-1).scroll = 0
        back()
      },
    )
  }
  const body =
    (b
      ? `<div class="batch ${b.color}">Meal prep · ${b.slots.indexOf(k) + 1}/${b.n} · ${cook ? 'Cook today' : 'Reheat'}</div>`
      : meal && config.pins[k] != null
        ? icon('pin') + ' Pinned'
        : '') +
    (r.photo ? `<img class="hero" alt="" src="${esc(r.photo)}">` : '') +
    `<div class="row title"><h1>${esc(r.name)}</h1>${r.photo ? '' : picture(r)}</div>` +
    hint(
      (r.mins ? r.mins + ' min · ' : '') +
        'Makes ' +
        r.n +
        ' serving' +
        (r.n === 1 ? '' : 's') +
        ' · ' +
        (r.roles.join(', ') || 'Any meal'),
    ) +
    tagList(r) +
    (!meal
      ? list(affected, hint) +
        (blocked(r)
          ? error('Can’t be planned · ' + esc(blocked(r))) +
            (r.unsynced
              ? btn('Retry sync', () => {
                  r.unsynced = false
                  pool.push(r.id)
                  paint()
                })
              : btn('Fix ingredient weight', () => editRecipe(r)))
          : '')
      : '') +
    (reheat
      ? subtitle('Reheat one serving') +
        hint('Reheat your portion of ' + esc(r.name) + ' from ' + date(b.cook) + '.')
      : subtitle('Ingredients · ' + (cook ? 'whole batch' : whole ? 'whole recipe' : 'one serving')) +
        list(
          r.list,
          (i) =>
            `<div class="line row">${esc(i.name)}<b>${+(i.q * (cook ? 1 : m / r.n)).toFixed(2)} ${esc(i.unit)}</b></div>`,
        ) +
        subtitle('Instructions') +
        '<ol>' +
        (list(r.steps, (t) => '<li>' + esc(t) + '</li>') || '<li>No instructions added.</li>') +
        '</ol>') +
    subtitle('Nutrition') +
    tabs(['Per serving', 'Whole recipe'], +whole, (i) => {
      s.whole = !!i
      paint()
    }) +
    dark(
      stats(
        r.v.map((v) => v * m),
        0,
      ),
    ) +
    expand('Micronutrients', micro(r.v[0], 0, m)) +
    btn('Edit recipe', () => editRecipe(r)) +
    (meal
      ? ''
      : btn('Duplicate', () => editRecipe(r, true)) +
        (!blocked(r)
          ? btn(pool.includes(r.id) ? '✓ In plan pool · Remove' : 'Add to plan pool', () => {
              toggle(pool, r.id)
              paint()
            })
          : '') +
        btn('Delete', remove))
  return meal
    ? sheet(
        slotName(k, config),
        body,
        primary(cooked.includes(k) ? 'Mark not cooked' : 'Mark cooked', () => {
          toggle(cooked, k)
          back()
        }),
      )
    : screen(bar('Recipe'), body)
}
let suggestion = true
function tagsPage() {
  return (
    title('Tag classes') +
    secondary(plus + ' New class', () => classEditor()) +
    list(classes, (c) =>
      box(
        line(
          `<i class="dot" style="background:${c.color}"></i> ${esc(c.name)}`,
          c.soft ? 'Soft · preferred' : 'Hard · required',
          () => classEditor(c),
        ) + wrap(list(c.tags, tag)),
      ),
    ) +
    (suggestion &&
    imported(starter[8]) &&
    classes.some((c) => c.tags.includes('quick')) &&
    !recipes[8].tags.includes('quick')
      ? subtitle('AI suggestions') +
        box(
          tag('quick') +
            ' · ' +
            esc(recipes[8].name) +
            hint('Waiting for approval') +
            wrap(
              list(['Approve', 'Reject'], (t, i) =>
                btn(t, () => {
                  if (!i) recipes[8].tags.push('quick')
                  suggestion = false
                  paint()
                }),
              ),
            ),
        )
      : '')
  )
}
function classEditor(original) {
  const c = clone(original || { name: '', soft: false, color: '#456989', tags: [] })
  const entries = c.tags.map((t) => ({ old: t, t }))
  function apply(remove) {
    const refs = [...recipes.map((r) => r.tags), ...config.schedule.rows.map((r) => r.tags)]
    for (const e of entries)
      if (e.old) {
        const t = remove ? '' : e.t.trim()
        for (const a of refs) if (a.includes(e.old)) a.splice(a.indexOf(e.old), 1, ...(t ? [t] : []))
        for (const k in config.req)
          if (config.req[k] === e.old) {
            if (t && !c.soft) config.req[k] = t
            else delete config.req[k]
          }
      }
    c.tags = entries.map((e) => e.t.trim()).filter(Boolean)
    if (remove) classes.splice(classes.indexOf(original), 1)
    else if (original) Object.assign(original, c)
    else classes.push(c)
    paint()
  }
  function show() {
    pop(
      original ? 'Edit class' : 'New class',
      field('Class name', c.name, (v) => (c.name = v)) +
        field('Colour', c.color, (v) => (c.color = v), 'color') +
        select(
          'How meals use these tags',
          ['Hard', 'Soft'],
          c.soft ? 'Soft' : 'Hard',
          (v) => (c.soft = v === 'Soft'),
        ) +
        hint(
          'Hard means only recipes with the requested tag can fill the meal. Soft means matches are preferred and none are ruled out.',
        ) +
        list(entries, (e) =>
          e.removed
            ? ''
            : `<div class="row">${field('Tag', e.t, (v) => (e.t = v))}${linkIcon(
                'x',
                'Remove tag',
                () => {
                  e.removed = true
                  e.t = ''
                  show()
                },
              )}</div>`,
        ) +
        btn(plus + ' Add tag', () => {
          entries.push({ t: '' })
          show()
        }) +
        '<div id="classError"></div>' +
        primary('Save class', () => {
          if (!c.name.trim()) return ($('#classError').innerHTML = error('Enter a class name.'))
          const names = [
            ...classes.filter((x) => x !== original).flatMap((x) => x.tags),
            ...entries.map((e) => e.t.trim()).filter(Boolean),
          ].map((t) => t.toLowerCase())
          if (new Set(names).size !== names.length)
            return ($('#classError').innerHTML = error(
              'That tag already belongs to a class. Choose another name.',
            ))
          apply(false)
        }) +
        (original
          ? btn('Remove class', () =>
              confirmAction(
                'Remove ' + esc(c.name) + '?',
                'This removes its tags from recipes and scheduled meals, including ' +
                  esc(c.tags.join(', ')) +
                  '.',
                'Remove class',
                () => apply(true),
                'Keep class',
                show,
              ),
            )
          : ''),
    )
  }
  show()
}
