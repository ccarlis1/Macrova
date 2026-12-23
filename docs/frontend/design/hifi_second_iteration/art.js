const main = document.querySelector('main'),
  dialog = document.querySelector('dialog')
const icons = {
  pot: 'M4 10h16v8q0 3-3 3H7q-3 0-3-3zm-3 2h3m16 0h3M3 7l17-3M9 5V3q0-2 4-1l1 3',
  pin: 'M14 2l8 8-2 1-2-1-5 6v4l-9-9h4l6-5-1-2zM8 16l-6 6',
  plus: 'M12 4v16M4 12h16',
  x: 'M5 5l14 14M5 19L19 5',
  down: 'M5 9l7 7 7-7',
  up: 'M5 15l7-7 7 7',
  spark: 'M10 4Q9 13 2 13q7 1 8 9 1-8 8-9-7 0-8-9M19 1v7m-3.5-3.5h7',
  calendar: 'M3 5h18v16H3zM7 2v6m10-6v6M3 10h18M8 15l3 3 5-5',
  book: 'M12 6Q8 3 2 4v15q6-1 10 2 4-3 10-2V4q-6-1-10 2v15',
  person: 'M12 3a4 4 0 1 0 .01 0M4 21a8 7 0 0 1 16 0',
  work: 'M3 8v8m3-11v14m12-14v14m3-11v8M6 12h12M1 12h2m18 0h2',
  tag: 'M3 3h9l10 10-9 9L3 12zM8 7a1 1 0 1 0 .1 0',
  enter: 'M21 5v11H4m6-6-6 6 6 6',
  back: 'M15 5l-7 7 7 7',
  trash: 'M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15m-9 5v5m4-5v5',
  camera: 'M2 7h5l2-3h6l2 3h5v14H2zM12 10a4 4 0 1 0 .1 0',
  check: 'M3 12l6 6 12-13',
}
const icon = (n) =>
  `<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="${icons[n]}"/></svg>`
const brand = `<div class="brand"><svg viewBox="0 0 32 34" fill="currentColor"><path d="M16 15C3 15 2 6 2 2q14 0 14 13M17 14Q17 1 31 0q0 12-14 14M16 17C-4 7-4 32 12 33l4-1 4 1c16-1 16-26-4-16" /><path d="M6 23q1-5 6-4" fill="none" stroke="#fffaf3" stroke-width="2" stroke-linecap="round"/></svg>Macrova</div>`
function art(type) {
  const pot = type === 4 || type === 5
  return `<svg class="art" viewBox="0 0 80 80" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
<path d="M20 69q21 4 41-1M27 73h22" opacity=".5"/>
${
  type === 2 || type === 10
    ? drawings.skillet
    : type === 11
      ? drawings.wrap
      : pot
        ? `<g transform="rotate(-14 37 22)"><path d="M10 24Q38 3 68 24Z M33 13q-3-10 10-5l1 6" fill="#fff7df"/><path d="M18 21l12-5"/></g>
<path d="M11 39Q-4 34 6 48h6m56-9q16-5 6 9h-7M11 35l3 23q2 10 26 9t26-9l3-23" fill="#fff6db"/>
<ellipse cx="40" cy="35" rx="29" ry="7" fill="${type === 5 ? '#edc16d' : '#e89263'}"/>
<path d="M17 46q24 7 46 0M20 51l1 7m4-6 1 9m4-8 1 9M20 35q2-5 7 0m4 2q1-6 7-2m4-2 5 4 4-4m3 4 5-3M51 27q-4-4 1-7m9 7q-4-4 0-7"/>`
        : `<path d="M28 61v5q12 5 24 0v-5M7 36q5 29 33 28t33-28" fill="#fff8e9"/>
<ellipse cx="40" cy="35" rx="33" ry="10" fill="#fff8e9"/>
<path d="M12 36Q26 8 45 22q14-2 23 14M14 46q25 12 52 0M20 51l5 7m1-5 5 7m2-6 4 7m2-6 3 6m3-7 3 6"/>
${
  type === 1
    ? drawings.oats
    : type === 6 || type === 7
      ? drawings.salad
      : type === 9
        ? drawings.pasta
        : type === 0
          ? `<path d="M37 25Q19 19 22 6q15 3 15 19Q36 9 51 8q0 14-14 17" fill="#ccd6aa"/><path d="M29 14l8 11 8-11"/>
<g fill="#ed9c9b"><circle cx="27" cy="30" r="7"/><circle cx="42" cy="32" r="8"/><circle cx="54" cy="26" r="6"/></g><path d="M25 27l4 2m-4 0 4-2m10 4 5 2m-4 0 3-4m9-4h3M14 36l4-2m11 5h3m22-2 5-2"/>`
          : `<path d="M42 31L69 4l2 2-26 26m5-1L77 12l1 3-25 17" fill="#f3bf83"/><path d="M18 34l4-2m2-4 3-2m6 3 4-2m-5 9 4-1m3 4 4-2m11 1 3-2m-30 3 1-2M33 22l4 1"/><path d="M20 20q-5-7 1-11m9 6q-4-5 1-11"/><path d="M22 34l4-3 3 4-4 2zM39 24l4-4 3 4-4 3z" fill="#e89465"/>`
}`
}</svg>`
}
Object.assign(icons, {
  sun: 'M3 17h18M6 21h12M6 17a6 6 0 0 1 12 0M12 3v4M3 7l3 3m12 0 3-3',
  noon: 'M12 6a6 6 0 1 0 .01 0M12 1v2m0 18v2M1 12h2m18 0h2M4 4l2 2m12 12 2 2M4 20l2-2M18 6l2-2',
  moon: 'M21 15A10 10 0 0 1 9 2a10 10 0 1 0 12 13Z',
})

// Small illustrations use the same dark outline as the original breakfast bowl.
const drawings = {
  skillet: `<path fill="#fff6db" d="M51 27 72 9q7-2 5 5L57 34M6 41q4 23 30 23t29-23"/>
 <ellipse cx="35.5" cy="40" rx="30" ry="16" fill="#f9aa88"/>
 <path d="M13 40q2-12 14-10t10 10q-2 10-15 7t-9-7M39 39q3-13 15-6 12 9-3 14-13 3-12-8" fill="#fff9ec"/>
 <g fill="#f9ce72"><circle cx="24" cy="39" r="5"/><circle cx="49" cy="39" r="5"/></g>
 <path d="M18 19q-6-4 0-8m10 8q-6-6 0-13m9 14q-5-4 0-8M19 55l2 4m4-3 1 5m4-4 1 5"/>`,
  oats: `<path d="M43 27 64 5q7-3 6 4L48 32" fill="#eed4ad"/><path d="M19 34q3-6 6 0m6 3 3-2m7 2 4-2m7 0 4 1M18 21q-5-5 0-10m9 6q-5-6 0-11"/><ellipse cx="31" cy="27" rx="6" ry="4" fill="#f5da95"/><ellipse cx="48" cy="30" rx="6" ry="4" fill="#f5da95"/>`,
  salad: `<path d="M32 31Q7 30 8 12q23-2 24 19M35 26Q22 13 36 5q10 6 0 21M47 25Q47 6 69 11q-3 17-22 14" fill="#c2d3a1"/><path d="M16 17l16 13m15-5 14-10"/><path d="M18 33q5-9 10-2t-10 2M36 28q7-8 11 0t-11 0M50 35q8-10 11-1t-11 1" fill="#eda88e"/><path d="M31 36l5-2m5 6 5-2"/>`,
  pasta: `<path d="M17 36q12-20 23-8t21 6M19 40q8-20 20-7t25 1M25 41q7-10 14-3t16 2M27 29Q35 12 53 27M45 21Q45 8 63 8q-3 15-18 13" fill="#e6bc85"/><path d="M24 24q-7-6 0-13m10 7q-6-6 0-13"/>`,
  wrap: `<g transform="rotate(30 40 40)"><path d="M23 28q-4-19 9-13 8-15 12-2 12-4 12 13" fill="#c4d19c"/><path d="M21 24q15-6 38-1l-6 39q-10 7-25 2Z" fill="#f6dbab"/><path d="M22 25l31 28M58 24 40 42M29 49l2 8m3-5 1 6"/></g>`,
}
