const $ = (s) => document.querySelector(s)
const esc = (v) =>
  String(v ?? '')
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;')
const list = (arr, fn) => arr.map(fn).join('')
const range = (n) => Array.from({ length: n }, (_, i) => i)
const toggle = (a, v) => (a.includes(v) ? a.splice(a.indexOf(v), 1) : a.push(v))
const plus = icon('plus'),
  tick = icon('check'),
  cross = icon('x')
let handlers = [],
  stack = [],
  cur,
  modal
function action(fn) {
  return handlers.push(fn) - 1
}
function btn(text, fn, cls = 'link', attrs = '') {
  return `<button class="${cls}" ${fn ? `data-click="${action(fn)}"` : 'disabled'} ${attrs}>${text}</button>`
}
const primary = (t, f) => btn(t, f, 'primary full')
const secondary = (t, f) => btn(t, f, 'secondary full')
const chip = (text, on, f) => btn(text, f, on ? 'chosen' : '', `aria-pressed="${!!on}"`)
const field = (label, value, fn, type = 'text', attrs = '') =>
  `<label class="field">${label}<input type="${type}" value="${esc(value)}" data-input="${action(fn)}" ${attrs}></label>`
const select = (label, options, value, fn) =>
  `<label class="field">${label}<select aria-label="${esc(label)}" data-change="${action(fn)}">${list(options, (x) => `<option ${x === value ? 'selected' : ''}>${esc(x)}</option>`)}</select></label>`
const subtitle = (t) => `<h2 class="title">${t}</h2>`
const hint = (t) => `<p class="hint">${t}</p>`
const error = (t) => (t ? `<p class="error" role="alert">${t}</p>` : '')
const box = (t) => `<div class="box">${t}</div>`
const expand = (t, html, open = false) =>
  `<details ${open ? 'open' : ''}><summary>${t}</summary>${html}</details>`
const line = (t, sub, f) => btn(`<span>${t}<small>${sub}</small></span>${icon('back')}`, f, 'line')
const tabs = (options, i, fn) =>
  `<div class="tabs">${list(options, (t, j) => btn(t, () => fn(j), i === j ? 'on' : ''))}</div>`
const linkIcon = (s, label, fn) => btn(icon(s), fn, 'icon', `aria-label="${label}"`)
const bar = (t, right = '', close = back, sheet = false) =>
  `<header>${linkIcon(sheet ? 'x' : 'back', sheet ? 'Close' : 'Back', close)}<h2>${t}</h2>${right || '<span class="icon"></span>'}</header>`
const appBar = (t = brand) => `<header>${t}${ai('Ask Macrova')}</header>`
function ai(label, needsKey = false) {
  return btn(
    icon('spark') + label,
    () =>
      pop(
        label,
        hint(
          needsKey
            ? 'Add an AI key in Settings to use this feature.'
            : 'This feature isn’t available yet.',
        ) + secondary('Settings', () => editProfile(4)),
      ),
    'ai',
  )
}
function nav(i) {
  return `<nav>${list(['Plan', 'Recipes', 'Profile'], (t, j) =>
    btn(
      icon(['calendar', 'book', 'person'][j]) + t,
      () => {
        if (!j) day = 0
        root([home, library, profilePage][j])
        if (!j && !meals.length && available().length) setup()
      },
      j === i ? 'active' : '',
    ),
  )}</nav>`
}
const foot = (t) => `<footer>${t}</footer>`
function screen(header, body, bottom = '', cls = '') {
  main.className = cls
  return (
    header +
    (offline
      ? `<div class="banner row">Offline. Changes are kept on this device and will sync when you reconnect.${btn(
          'Retry',
          () => {
            offline = false
            paint()
          },
        )}</div>`
      : '') +
    `<section>${body}</section>` +
    bottom
  )
}
function sheet(title, content, action = '', close = back) {
  return screen(bar(title, '', close, true), content, action ? foot(action) : '', 'sheet')
}
function remember() {
  if (cur) {
    cur.scroll = $('section')?.scrollTop || 0
    cur.open = [...main.querySelectorAll('details')].map((d) => d.open)
  }
}
function paint(keep = true) {
  if (keep) remember()
  dialog.close()
  modal = null
  handlers = []
  main.innerHTML = cur.view(cur)
  if (cur.open)
    main.querySelectorAll('details').forEach((el, i) => {
      if (cur.open[i] != null) el.open = cur.open[i]
    })
  $('section').scrollTop = cur.scroll || 0
  cur.after?.()
}
function push(view, s = {}) {
  remember()
  stack.push(cur)
  cur = { view, ...s }
  paint(false)
}
function root(view, s = {}) {
  stack = []
  cur = { view, ...s }
  paint(false)
}
function back() {
  cur = stack.pop() || { view: home }
  paint(false)
}
function pop(title, body, cancel = () => dialog.close()) {
  modal = cancel
  dialog.innerHTML = `<div class="row"><h2>${title}</h2>${linkIcon('x', 'Close', cancel)}</div>${body}`
  if (!dialog.open) dialog.showModal()
  dialog.scrollTop = 0
}
dialog.oncancel = (e) => {
  e.preventDefault()
  modal?.()
}
function confirmAction(title, text, label, fn, keep = 'Keep editing', cancel = () => dialog.close()) {
  pop(
    title,
    hint(text) +
      primary(label, () => {
        dialog.close()
        fn()
      }) +
      btn(keep, cancel, 'link full'),
    cancel,
  )
}
for (const type of ['click', 'input', 'change', 'keydown', 'dragstart', 'drop']) {
  document.addEventListener(type, (e) => {
    const el = e.target.closest('[data-' + type + ']')
    if (el) {
      if (type === 'drop') e.preventDefault()
      handlers[el.dataset[type]]?.(el.value, el, e)
    }
  })
}
function swipe(el, fn) {
  let start
  el.ontouchstart = (e) => (start = e.touches[0])
  el.ontouchend = (e) => {
    if (!start) return
    let dx = e.changedTouches[0].clientX - start.clientX,
      dy = e.changedTouches[0].clientY - start.clientY
    if (Math.abs(dx) > 45 && Math.abs(dx) > Math.abs(dy) * 1.5) fn(dx < 0 ? 1 : -1)
  }
}
function stats(vals, mult = 1) {
  return `<div class="stats">${list(vals, (v, i) => {
    let goal = targets[i] * mult,
      u = i ? 'g' : ' kcal'
    return `<div><small>${['Calories', 'Protein', 'Carbs', 'Fat'][i]}</small><span class="number">${fmt(v)}${i ? 'g' : ''}</span>${goal ? `<div class="meter"><div style="width:${(v * 100) / goal}%"></div></div><small>of ${fmt(goal)}${u}</small>` : targets[i] ? `<small>${Math.round((v / targets[i]) * 100)}% daily</small>` : ''}</div>`
  })}</div>`
}
// Illustrative food amounts stay independent of edits to the user's targets.
function nutrientAmount(kcal, i) {
  const fraction = { 2: 0.96, 3: 0.76, 18: 0.84, 19: 0.82 }[i] ?? 1.05 + (i % 3) / 10
  return +((goals[i] * fraction * kcal) / 2160).toFixed(2)
}
function micro(kcal, n = 0, multiplier = 1) {
  return (
    '<div class="micro ' +
    (n ? 'plan-micro' : '') +
    '">' +
    list(nutrients, (t, i) => {
      const amount = +(nutrientAmount(kcal, i) * multiplier).toFixed(2)
      const target = +(n * (profile.goals[i] || 0)).toFixed(2)
      const percent =
        target && i !== sodium && amount < target
          ? '<small>' + Math.floor((amount * 100) / target) + '% of goal</small>'
          : ''
      return (
        '<div class="row" data-nutrient="' +
        i +
        '"><span>' +
        t +
        (i === sodium ? ' limit' : '') +
        '</span><b>' +
        amount +
        (target ? ' / ' + target : '') +
        ' ' +
        unit(i) +
        percent +
        '</b></div>'
      )
    }) +
    '</div>'
  )
}
function picture(r) {
  return r.photo ? `<img class="art" alt="${esc(r.name)}" src="${esc(r.photo)}">` : art(r.id)
}
function tag(t) {
  const c = classes.find((c) => c.tags.includes(t))
  return `<span class="${c?.soft ? 'soft' : 'tag'}"><i class="dot" style="background:${c?.color || '#655'}"></i> ${esc(t)}</span>`
}
const tagList = (r) => `<div class="tags">${list(r.tags, tag)}</div>`
function tagOptions(selected, fn, hard = false) {
  return list(
    classes.filter((c) => !hard || !c.soft),
    (c) =>
      `<b>${esc(c.name)}</b><div class="wrap">${list(c.tags, (t) => chip(tag(t), selected.includes(t), () => fn(t)))}</div>`,
  )
}
