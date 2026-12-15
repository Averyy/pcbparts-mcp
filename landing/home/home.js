const $ = (s) => document.querySelector(s)
const $$ = (s) => [...document.querySelectorAll(s)]
const queries = [
  "ESP32-S3-WROOM-1",
  "10uH toroidal inductor",
  "10k through hole resistor",
  "RP2040",
  "tactile switch",
  "12MHz crystal through hole",
  "SMA connector",
  "10uF 16V tantalum",
  "100uF 16V electrolytic",
  "LM358",
  "USB-C",
  "pressure sensor",
  "ESP32",
  "green LED through hole",
  "10k 0603 1%",
  "3 pin 2.54mm header",
  "microphone",
  "10k trimmer through hole",
  "SCA0806H",
  "microSD connector",
  "PTC fuse through hole",
  "SOT-23 transistor",
  "white LED 3535",
  "1N4148 DO-35",
]
const names = [
  "Wi-Fi module",
  "Toroidal inductor",
  "Axial resistor",
  "Microcontroller",
  "Tactile switch",
  "12 MHz crystal",
  "SMA connector",
  "Tantalum capacitor",
  "Electrolytic capacitor",
  "Op amp",
  "USB-C connector",
  "Pressure sensor",
  "Wi-Fi module",
  "Green LED",
  "Chip resistor",
  "Pin header",
  "Microphone",
  "Trimmer",
  "Air-core inductor",
  "Card socket",
  "Resettable fuse",
  "Transistor",
  "White LED",
  "Signal diode",
]
const arcOrder = [0, 4, 10, 13, 7, 3, 8, 22, 16, 19, 21, 14, 12, 17, 15, 23, 18, 20, 6, 2, 11, 5, 9, 1]
const stageRows = [
  [0, 4, 7, 9, 5, 2, 19, 6, 23, 17, 12, 13],
  [1, 10, 14, 16, 18, 21, 20, 11, 3, 15, 22, 8],
]
const arcInterval = 4600
const steady = CSS.supports("animation-timing-function", "linear(0, .25, .5, .75, 1)")
  ? "linear(0, .25, .5, .75, 1)"
  : "linear"
const compact = matchMedia("(max-width:620px)")
const narrowFooter = matchMedia("(max-width:1240px)")
let rotation = [],
  rotationRunning,
  pinned,
  transferMotion,
  gripMotion
const reduced = matchMedia("(prefers-reduced-motion: reduce)")
const endpoint = $("#demo").dataset.endpoint
let selected = 0,
  custom = false,
  playing = !reduced.matches,
  run = 0,
  advance,
  request,
  lastQuery = queries[0]
const field = $("#q"),
  rail = $("#rail"),
  body = $("tbody"),
  socket = $(".socket")
const unpin = $("#unpin"),
  demo = $("#demo"),
  summary = $("#summary"),
  source = $("#source"),
  dates = $("#dates"),
  previous = $("#previous")
const dial = $(".dial")
const makeReader = () => $("#reader").content.firstElementChild.cloneNode(true)
let reader = makeReader()
let hovered,
  restore,
  editing = false,
  tracking,
  pointer,
  clickedAt,
  demoVisible = true
function picture(id) {
  const img = document.createElement("span")
  img.style.backgroundImage = id < 12 ? "var(--sheet-one)" : "var(--sheet-two)"
  img.style.backgroundPosition = ((id % 4) * 100) / 3 + "% " + Math.floor((id % 12) / 4) * 50 + "%"
  return img
}
function makePart(id) {
  const item = document.createElement("button")
  item.type = "button"
  item.className = "part"
  item.dataset.index = id
  const label = names[id] + " · Search " + queries[id]

  item.setAttribute("aria-label", label)
  item.append(picture(id))
  item.addEventListener("click", () => manual(id, item))
  return item
}
function buildColumns() {
  const columns = $(".columns")
  const rows = narrowFooter.matches
    ? stageRows
    : stageRows.flatMap((row) => [row.filter((_, i) => i % 2 === 0), row.filter((_, i) => i % 2 === 1)])
  if (columns.childElementCount === rows.length) return
  columns.replaceChildren()
  for (const row of rows) {
    const track = document.createElement("div")
    track.className = "track"
    const strip = document.createElement("div")
    for (const id of row) {
      const cell = document.createElement("i")
      cell.className = "part"
      cell.dataset.index = id
      cell.append(picture(id))
      strip.append(cell)
    }
    track.append(strip, strip.cloneNode(true), strip.cloneNode(true))
    columns.append(track)
  }
}
narrowFooter.addEventListener("change", buildColumns)
function updateRotation() {
  const run = playing && !document.hidden && !$("dialog[open]")
  if (run === rotationRunning) return
  rotationRunning = run
  for (const animation of rotation) {
    if (run && animation.playState !== "running") animation.play()
    else if (!run && animation.playState !== "paused") animation.pause()
  }
}
const arcSweep = () => (compact.matches ? 120 : 60)
const arcRadius = () => (compact.matches ? 5.93 : 11.85)
function arcPath() {
  const sweep = arcSweep()
  const radius = arcRadius() * 100
  return [-sweep, sweep].map((angle) => ({
    transform: "translateY(-" + radius + "%) rotate(" + angle + "deg) translateY(" + radius + "%)",
  }))
}
function drawDial() {
  const box = dial.getBoundingClientRect()
  const led = $(".tool i").getBoundingClientRect()
  const slot = box.height / 2.9
  if (!slot) return
  const radius = slot * arcRadius(),
    cx = box.width / 2,
    cy = box.height - slot * 0.565 - radius
  const inner = radius - slot * 0.555,
    outer = radius + slot * 0.555
  const height = (r, x) => cy + Math.sqrt(r * r - (x - cx) ** 2)
  const line = (r) => "M0 " + height(r, 0) + " A" + r + " " + r + " 0 0 0 " + box.width + " " + height(r, 0)
  const marks = []
  const spacing = compact.matches ? 11 : 14
  for (let i = 1; i * spacing < radius * Math.asin(cx / inner); i++) {
    const angle = (i * spacing) / radius
    const length = i % 5 === 0 ? 5.5 : 2.5
    for (const side of [-1, 1]) {
      const point = (r) =>
        (cx + side * r * Math.sin(angle)).toFixed(2) + " " + (cy + r * Math.cos(angle)).toFixed(2)
      marks.push("M" + point(outer) + "L" + point(outer - length))
      if (i % 5 === 0) marks.push("M" + point(inner) + "L" + point(inner + length))
    }
  }
  const x = led.x + led.width / 2 - box.left,
    y = led.y + led.height / 2 - box.top
  const corner = x + Math.min(22, (cx - x) / 4, y - cy - outer - 10)
  const bend = height(outer, corner)
  const trace = corner + " " + bend + " L" + x + " " + (bend + corner - x) + " V" + y
  $(".dial-lines").setAttribute("d", line(inner) + line(outer))
  $(".graduations").setAttribute("d", marks.join(""))
  $(".contact").setAttribute("transform", "translate(" + cx + " " + (cy + outer) + ")")
  $(".circuit").setAttribute("d", "M" + trace)
  $(".current").setAttribute(
    "d",
    "M" + cx + " " + (cy + outer) + "A" + outer + " " + outer + " 0 0 1 " + trace,
  )
}
const gauge = new ResizeObserver(drawDial)
gauge.observe(rail)
gauge.observe($("#demo .line"))
gauge.observe($("#demo .tool"))
compact.addEventListener("change", () => {
  if (!rotation.length) return
  const path = arcPath()
  for (const motion of rotation) motion.effect.setKeyframes(path)
})
function centerPart() {
  const index = Math.round((rotation[0].currentTime || 0) / arcInterval) % arcOrder.length
  return rotation[(arcOrder.length - index) % arcOrder.length].effect.target.firstElementChild
}
function selectCenter(transfer = false) {
  const next = centerPart()
  if (next.classList.contains("active")) {
    frame(+next.dataset.index, next)
    schedule()
    return
  }
  const index = arcOrder.indexOf(+next.dataset.index)
  const adjacent = arcOrder[(index + 1) % arcOrder.length] === selected && !custom
  inspect(+next.dataset.index, next)
  if (!transfer || !adjacent || reduced.matches) return
  const step = (2 * arcSweep()) / arcOrder.length
  transferMotion = reader.animate([{ rotate: step + "deg" }, { rotate: "0deg" }], {
    duration: 360,
    easing: "cubic-bezier(.32,.04,.16,1)",
  })
  arrival.push(
    $(".current").animate(
      [
        { strokeDashoffset: ".11", opacity: 0 },
        { opacity: 1, offset: 0.12 },
        { opacity: 0.86, offset: 0.82 },
        { strokeDashoffset: "-1", opacity: 0 },
      ],
      { duration: 445, delay: 105, easing: "cubic-bezier(.28,.12,.36,1)" },
    ),
  )
  arrival.push(
    $(".tool i").animate(
      [{ scale: "1" }, { scale: "1.55", background: "var(--pcb-copper)", offset: 0.25 }, { scale: "1" }],
      { duration: 330, delay: 455, easing: "ease-out" },
    ),
  )
}
function build() {
  rail.tabIndex = 0
  rail.setAttribute("role", "group")
  rail.setAttribute(
    "aria-label",
    "Component carousel. Arrow keys select a part. Escape unpins it. Space pauses or resumes movement.",
  )
  buildColumns()
  const track = document.createElement("div")
  track.className = "track"
  rail.append(track)
  const path = arcPath()
  arcOrder.forEach((id, i) => {
    const cell = document.createElement("div")
    cell.className = "carrier"
    const part = makePart(id)
    part.tabIndex = -1
    part.setAttribute("aria-pressed", "false")
    const outline = makeReader()
    outline.className = "rim"
    part.append(outline)
    cell.append(part)
    track.append(cell)
    const offset = (i + arcOrder.length / 2) % arcOrder.length
    rotation.push(
      cell.animate(path, {
        duration: arcInterval * arcOrder.length,
        delay: -offset * arcInterval,
        iterations: Infinity,
        easing: steady,
      }),
    )
  })
  position()
}
function frame(id, part) {
  const next = id === null ? null : part || rail.querySelector('[data-index="' + id + '"]')
  const same = reader.parentElement === next
  const mode = next && next === pinned ? "pinned" : next && next === hovered ? "preview" : "auto"
  if (rail.dataset.mode !== mode) {
    rail.dataset.mode = mode
    if (mode !== "auto") transferMotion?.cancel()
  }

  if (same) return
  reader.parentElement?.classList.remove("active")
  transferMotion?.cancel()
  gripMotion?.cancel()
  reader.classList.remove("reader")
  if (!next) {
    reader = makeReader()
    return
  }
  next.classList.add("active")
  reader = next.lastElementChild
  reader.classList.add("reader")
  if (next !== pinned && !reduced.matches) {
    gripMotion = reader.firstElementChild.animate([{ transform: "scale(1.07)" }, { transform: "scale(1)" }], {
      duration: hovered ? 165 : 335,
      easing: "cubic-bezier(.22,.72,.25,1)",
    })
  }
}
function sample(part) {
  const picture = part.firstElementChild.cloneNode(false)
  picture.className = "sample"
  picture.dataset.index = part.dataset.index
  return picture
}
function position(part) {
  socket.querySelector(".leaving")?.remove()
  const old = socket.querySelector(".sample")
  if (old && !custom && !hovered && !reduced.matches && +old.dataset.index !== selected) {
    old.classList.add("leaving")
    old.onanimationend = () => old.remove()
  } else old?.remove()
  frame(custom ? null : selected, part)
  if (!custom) socket.append(sample(reader.parentElement))
}
const number = new Intl.NumberFormat("en-US")
const date = new Intl.DateTimeFormat("en-GB", {
  day: "numeric",
  month: "short",
  year: "numeric",
  timeZone: "UTC",
})
function setText(el, value) {
  if (el.textContent !== value) el.textContent = value
}
const resultsLink = $("#all-results")
const cache = new Map()
const stamp = (v) => (v ? date.format(new Date(v.slice(0, 10) + "T00:00:00Z")) : "unavailable")
function show(result) {
  setText(source, "JLCPCB catalog")
  const items = result.results.slice(0, 4)
  const count = items.length
  resultsLink.href = "/parts/?" + new URLSearchParams({ q: lastQuery })
  resultsLink.textContent = count ? "View results →" : "Try filters →"
  while (body.rows.length > count) body.deleteRow(-1)
  setText(
    summary,
    count
      ? (count < result.total ? "Showing " + count + " of " : "") +
          number.format(result.total) +
          (result.total === 1 ? " match" : " matches")
      : "No matches. Try a part number or a less specific query.",
  )
  resultsLink.setAttribute(
    "aria-label",
    count ? summary.textContent + " · View results for " + lastQuery : "Try filters",
  )
  const noMatches = count === 0
  if (body.parentElement.hidden !== noMatches) body.parentElement.hidden = noMatches

  setText(dates, "Stock · " + stamp(result.data_as_of) + "     /     Prices · " + stamp(result.prices_as_of))
  for (const [i, r] of items.entries()) {
    const row = body.rows[i] || body.insertRow()
    let column = 0
    for (const value of [
      r.lcsc,
      r.model,
      r.package || "—",
      r.price == null ? "—" : "$" + r.price.toFixed(4),
      number.format(r.stock),
    ]) {
      const cell = row.cells[column++] || row.insertCell()
      if (cell.textContent === value) continue
      cell.textContent = value ?? "—"
      cell.title = cell.textContent
    }
  }
  demo.removeAttribute("aria-busy")
}
let arrival = []
function animateSearch() {
  arrival.forEach((animation) => animation.cancel())
  arrival = []
  if (reduced.matches || !demoVisible || document.hidden) return
  const quick = Boolean(hovered)
  const play = (el, steps, duration, delay = 0) => {
    arrival.push(
      el.animate(steps, { duration, delay, fill: "backwards", easing: "cubic-bezier(.2,.74,.22,1)" }),
    )
  }
  const tile = socket.querySelector(".sample:not(.leaving)")
  if (tile)
    play(
      tile,
      [
        { translate: quick ? "14% 0" : "103% 0", scale: ".86", rotate: "10deg", opacity: quick ? 0.7 : 0 },
        { translate: "0 0", scale: "1", rotate: "0deg" },
      ],
      quick ? 170 : 345,
      quick ? 0 : 82,
    )
  if (document.activeElement !== field) {
    play(
      field,
      [
        { opacity: quick ? 0.8 : 0.25, translate: quick ? "0 2px" : "0 8px" },
        { opacity: 1, translate: "0 0" },
      ],
      quick ? 130 : 315,
    )
  }
  if (quick) return
  play(summary, [{ opacity: 0.6 }, { opacity: 1 }], 140)
  for (const [i, row] of [...body.rows].entries()) {
    play(row, [{ opacity: 0.58 }, { opacity: 1 }], 145, 26 * i)
  }
}
function failure(message) {
  resultsLink.href = "/parts/?" + new URLSearchParams({ q: lastQuery })
  resultsLink.removeAttribute("aria-label")
  resultsLink.textContent = "Part search →"
  $("#summary").textContent = message
  $("table").hidden = true
  body.replaceChildren()
  $("#dates").textContent = ""
  $("#demo").removeAttribute("aria-busy")
}

let handoff
function schedule() {
  clearTimeout(advance)
  cancelAnimationFrame(handoff)
  updateRotation()
  if (
    !playing ||
    !demoVisible ||
    editing ||
    pinned ||
    hovered ||
    document.hidden ||
    $("dialog[open]") ||
    demo.hasAttribute("aria-busy")
  )
    return
  const elapsed = rotation[0].currentTime || 0
  const untilNext = arcInterval - ((elapsed + arcInterval / 2) % arcInterval)
  advance = setTimeout(() => {
    handoff = requestAnimationFrame(() => {
      if (
        !playing ||
        !demoVisible ||
        editing ||
        pinned ||
        hovered ||
        document.hidden ||
        $("dialog[open]") ||
        !rotation.length
      )
        return
      selectCenter(true)
    })
  }, untilNext)
}
async function search(query, typed = false) {
  const token = ++run
  request?.abort()
  clearTimeout(advance)
  lastQuery = query
  setText(previous, "")
  field.value = query
  const cached = cache.get(query)
  if (cached && Date.now() - cached.at < 86400000) {
    show(cached.data)
    animateSearch()
    schedule()
    return
  }
  demo.setAttribute("aria-busy", "true")
  setText(summary, body.rows.length ? "Searching… Previous results below." : "Searching JLCPCB…")
  const controller = new AbortController()
  request = controller
  try {
    const options = { signal: controller.signal }
    if (typed) options.headers = { "X-Search-Source": "typed" }
    const res = await fetch(endpoint + "?" + new URLSearchParams({ q: query }), options)
    const payload = await res.json()
    if (token !== run) return
    if (!res.ok || !Array.isArray(payload.results) || payload.error) {
      failure(payload.error || "Search unavailable. Please try again.")
      return
    }
    if (queries.includes(query)) cache.set(query, { at: Date.now(), data: payload })
    show(payload)
    animateSearch()
  } catch (error) {
    if (token === run && error.name !== "AbortError") failure("Search unavailable. Please try again.")
  } finally {
    if (token === run) schedule()
  }
}
function setPlayback(value) {
  if (value) editing = false
  playing = value
  document.body.classList.toggle("paused", !playing)
  schedule()
}
function setPin(part) {
  pinned?.setAttribute("aria-pressed", "false")
  pinned = part
  pinned?.setAttribute("aria-pressed", "true")
  unpin.hidden = !pinned
}
function releasePin() {
  if (!pinned) return
  setPin(null)
  restore = null
  clearHover()
  editing = false
  selectCenter()
}
unpin.onclick = releasePin
for (const suggestion of $$(".suggestions [data-part]")) {
  suggestion.addEventListener("click", () => manual(Number(suggestion.dataset.part)))
}
function manual(id, part) {
  restore = null
  clickedAt = hovered ? pointer : null
  if (part && part === pinned) {
    releasePin()
    return
  }
  part = part || rail.querySelector('[data-index="' + id + '"]')
  clearHover()
  setPin(part)
  editing = false
  inspect(id, part)
}
function inspect(id, part, query = queries[id]) {
  if (query === lastQuery && field.value === query && !custom && id === selected) {
    frame(id, part)
    schedule()
    return
  }
  custom = id === null
  if (!custom) selected = id
  position(part)
  search(query)
}
function clearHover() {
  clearTimeout(tracking)
  tracking = null
  hovered = null
}
function resetPreview() {
  if (!restore) return
  const { id, query } = restore
  restore = null
  if (playing && id !== null && !pinned) {
    selectCenter()
    return
  }
  inspect(id, pinned, query)
}
function followPointer(part) {
  clearTimeout(tracking)
  if (!part) {
    leaveRail()
    return
  }
  const delay = 64
  tracking = setTimeout(
    () => followPointer(document.elementFromPoint(pointer.x, pointer.y)?.closest(".track .part")),
    delay,
  )
  if (hovered === part) return
  hovered = part
  clearTimeout(advance)
  restore ??= { id: custom ? null : selected, query: lastQuery }
  inspect(+part.dataset.index, part)
}
function leaveRail() {
  clickedAt = null
  clearHover()
  if (restore) resetPreview()
  else if (playing && !custom && !editing && !pinned) selectCenter()
  else schedule()
}
function point(e) {
  if (e.pointerType === "touch" || e.buttons || document.activeElement === field || field.value !== lastQuery)
    return
  if (clickedAt && clickedAt.x === e.clientX && clickedAt.y === e.clientY) return
  clickedAt = null
  pointer = { x: e.clientX, y: e.clientY }
  const part = e.target.closest(".part")
  if (part !== hovered) followPointer(part)
}
rail.addEventListener("pointerover", point)
rail.addEventListener("pointermove", point)
rail.addEventListener("pointerleave", (e) => {
  if (e.pointerType !== "touch") leaveRail()
})
window.addEventListener("blur", () => {
  if (hovered) leaveRail()
})
function stopEditingCycle() {
  clearHover()
  restore = null
  editing = true
  clearTimeout(advance)
}
field.onfocus = () => {
  const takeover = playing && !editing
  stopEditingCycle()
  if (takeover) field.select()
}
field.onblur = () => {
  if (editing && field.value === lastQuery && !custom) {
    editing = false
    schedule()
  }
}
field.oninput = () => {
  stopEditingCycle()
  $("#previous").textContent = field.value.trim() === lastQuery ? "" : "Previous search · " + lastQuery
}
$("#query").onsubmit = (e) => {
  e.preventDefault()
  const text = field.value.trim()
  if (!text) return
  setPin(null)
  stopEditingCycle()
  const id = queries.findIndex((q) => q.toLowerCase() === text.toLowerCase())
  custom = id < 0
  if (!custom) selected = id
  position()
  search(text, true)
}
document.addEventListener("keydown", (e) => {
  if (e.defaultPrevented || e.target === field || $("dialog[open]") || e.altKey || e.ctrlKey || e.metaKey)
    return
  if (pinned && e.key === "Escape") {
    releasePin()
    return
  }
  if (e.target === rail && e.key === " ") {
    e.preventDefault()
    if (!e.repeat) setPlayback(!playing)
    return
  }
  if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
    if (e.target !== rail) return
    e.preventDefault()
    const step = e.key === "ArrowLeft" ? -1 : 1
    const current = custom ? +centerPart().dataset.index : selected
    clearHover()
    manual(arcOrder[(arcOrder.indexOf(current) - step + arcOrder.length) % arcOrder.length])
  }
})
document.addEventListener("visibilitychange", schedule)
new IntersectionObserver(([entry]) => {
  const returning = entry.isIntersecting && !demoVisible
  demoVisible = entry.isIntersecting
  if (returning && playing && !custom && !editing && !pinned && !hovered && rotation.length) selectCenter()
  else schedule()
}).observe($(".hero"))
reduced.addEventListener("change", () => {
  if (reduced.matches) setPlayback(false)
})
for (const dialog of $$("dialog")) {
  dialog.addEventListener("close", schedule)
  dialog.addEventListener("click", (e) => {
    if (e.target === dialog) {
      const r = dialog.getBoundingClientRect()
      if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom)
        dialog.close()
    }
  })
}
const setupDialog = $("#setup-dialog")
function showCommand() {
  const selected = setupDialog.querySelector("input:checked").value
  for (const line of setupDialog.querySelectorAll(".copyline")) {
    line.toggleAttribute("data-current", line.id === selected)
  }
}
setupDialog.addEventListener("change", showCommand)
$('[data-open="setup"]').onclick = (event) => {
  event.preventDefault()
  event.currentTarget.focus({ preventScroll: true })
  showCommand()
  $("#setup-title").toggleAttribute("autofocus", event.detail > 0)
  setupDialog.showModal()
  schedule()
}
$('#setup-dialog a[href="#connect"]').onclick = () => setupDialog.close()
const movingAnswers = new Set()
function reserveFaqSpace() {
  const site = $(".site")
  site.style.minHeight = ""
  if (!movingAnswers.size) return
  const bounds = site.getBoundingClientRect()
  let growth = 0,
    shrinkage = 0
  for (const answer of movingAnswers) {
    const visible = answer.getBoundingClientRect().height
    if (answer.parentElement.hasAttribute("data-closing")) shrinkage += visible
    else growth += Math.max(0, answer.scrollHeight - visible)
  }
  if (bounds.bottom - shrinkage >= innerHeight - 1) site.style.minHeight = bounds.height + growth + "px"
}
for (const details of $$(".faq details")) {
  const answer = details.querySelector(".answer")
  let motion
  details.querySelector("summary").addEventListener("click", (event) => {
    if (!answer.animate || reduced.matches) return
    event.preventDefault()
    const opening = !details.open || details.hasAttribute("data-closing")
    const closed = { height: "0px", opacity: 0, transform: "translateY(-6px)" }
    const measure = () => {
      const style = getComputedStyle(answer)
      return { height: style.height, opacity: style.opacity, transform: style.transform }
    }
    const start = details.open ? measure() : closed
    motion?.cancel()
    details.open = true
    details.toggleAttribute("data-closing", !opening)
    movingAnswers.add(answer)
    reserveFaqSpace()
    motion = answer.animate([start, opening ? measure() : closed], {
      duration: opening ? 340 : 250,
      easing: "cubic-bezier(.22,.75,.25,1)",
      fill: "both",
    })
    motion.onfinish = () => {
      details.open = opening
      details.removeAttribute("data-closing")
      motion.cancel()
      motion = null
      movingAnswers.delete(answer)
      reserveFaqSpace()
    }
  })
}
const choices = $(".choices")
const tabs = $$(".choices button")
function fadeTabs() {
  choices.toggleAttribute("data-left", choices.scrollLeft > 1)
  choices.toggleAttribute("data-right", choices.scrollWidth - choices.clientWidth - choices.scrollLeft > 1)
}
choices.addEventListener("scroll", fadeTabs, { passive: true })
new ResizeObserver(fadeTabs).observe(choices)
document.fonts.ready.then(fadeTabs)
for (const button of $$(".tab-scroll")) {
  button.onclick = () => {
    choices.scrollBy({
      left: Number(button.dataset.step) * (choices.clientWidth - 2 * button.offsetWidth),
      behavior: reduced.matches ? "instant" : "smooth",
    })
  }
}
function selectTab(choice) {
  for (const tab of tabs) {
    const active = tab === choice
    tab.setAttribute("aria-selected", String(active))
    tab.tabIndex = active ? 0 : -1
    document.getElementById(tab.getAttribute("aria-controls")).hidden = !active
  }
  if (!compact.matches) return
  choices.scrollTo({
    left: choice.offsetLeft - (choices.clientWidth - choice.offsetWidth) / 2,
    behavior: reduced.matches ? "instant" : "smooth",
  })
}
for (const tab of tabs) tab.onclick = () => selectTab(tab)
choices.onkeydown = (event) => {
  const index = tabs.indexOf(event.target)
  let next
  if (event.key === "Home") next = tabs[0]
  else if (event.key === "End") next = tabs.at(-1)
  else if (event.key === "ArrowRight") next = tabs[(index + 1) % tabs.length]
  else if (event.key === "ArrowLeft") next = tabs.at(index - 1)
  else return
  event.preventDefault()
  next.focus({ preventScroll: true })
  selectTab(next)
}
async function copy(button, text) {
  if (button.hasAttribute("data-copied")) return
  const label = button.querySelector("small") || button.querySelector("span") || button
  const original = label.textContent
  button.setAttribute("data-copied", "")
  try {
    await navigator.clipboard.writeText(text)
    label.textContent = "Copied"
  } catch {
    label.textContent = "Select text"
    const node = button.matches(".example") ? button.firstElementChild : button.previousElementSibling
    if (node.matches("code,span")) window.getSelection().selectAllChildren(node)
    else {
      const box = document.createElement("textarea")
      box.readOnly = true
      box.value = text
      button.after(box)
      box.select()
      box.onblur = () => box.remove()
    }
  }
  setTimeout(() => {
    label.textContent = original
    button.removeAttribute("data-copied")
  }, 1700)
}
$$("[data-copy]").forEach((b) => (b.onclick = () => copy(b, b.previousElementSibling.textContent)))
$$(".example").forEach((b) => (b.onclick = () => copy(b, b.firstElementChild.textContent)))

build()
setPlayback(playing)
search(queries[0])

function usageDate(iso, options) {
  return new Date(iso + "T00:00:00Z").toLocaleDateString("en-US", { timeZone: "UTC", ...options })
}
function usageSpan(from, to) {
  const month = (iso) => usageDate(iso, { month: "long" })
  const day = (iso) => usageDate(iso, { day: "numeric" })
  return month(from) === month(to)
    ? month(from) + " " + day(from) + "–" + day(to)
    : usageDate(from, { month: "long", day: "numeric" }) + "–" + usageDate(to, { month: "long", day: "numeric" })
}
function showUsage(usage) {
  const field = (name) => document.querySelector('[data-usage="' + name + '"]')
  const plus = () => {
    const sign = document.createElement("span")
    sign.textContent = "+"
    return sign
  }
  const { calls, daily_users: users, median_ms: median } = usage
  if (calls) {
    const headline =
      calls >= 1e6 ? Math.floor(calls / 1e5) / 10 + "M" : calls >= 1e3 ? Math.floor(calls / 1e3) + "K" : String(calls)
    field("calls").replaceChildren(headline, plus())
    field("through").textContent =
      "Usage through " + usageDate(usage.calls_to, { month: "short", day: "numeric", year: "numeric" })
  }
  if (users) field("users").replaceChildren((users >= 25 ? Math.floor(users / 25) * 25 : users).toLocaleString("en-US"), plus())
  if (median) field("median").childNodes[1].nodeValue = String(median)
  if (calls && users && median)
    field("detail").textContent =
      "From " +
      usageDate(usage.calls_from, { month: "long", day: "numeric" }) +
      " through " +
      usageDate(usage.calls_to, { month: "long", day: "numeric" }) +
      ", the server handled " +
      calls.toLocaleString("en-US") +
      " tool calls. We estimate an average of " +
      users.toLocaleString("en-US") +
      " daily active users from " +
      usageSpan(usage.users_from, usage.users_to) +
      ", counting each combination of network address, app and version once per day. Hosted apps can share an address. The server answered at least half of measured tool calls within " +
      median +
      " ms from " +
      usageSpan(usage.latency_from, usage.latency_to) +
      "."
}
fetch("/mcp/usage")
  .then((response) => (response.ok ? response.json() : null))
  .then((usage) => usage && showUsage(usage))
  .catch(() => {})
