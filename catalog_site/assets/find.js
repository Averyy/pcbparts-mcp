const form = one("#find"),
  input = form.elements.q,
  panels = one("#rows"),
  selectors = all(".filters select"),
  count = one("#count")
const filters = one(".filters"),
  fields = all(".filters input"),
  guides = JSON.parse(panels.dataset.guides)
const matchLink = one("#reference-match")
const references = JSON.parse(matchLink.dataset.references)
const partKey = (value) => value.toUpperCase().replace(/[\s_+\-/]/g, "")

function showReference(query) {
  const key = partKey(query.replace(/\s+(pinout|datasheet|wiring|esphome)$/i, ""))
  const match = references.find((guide) => guide.terms.some((term) => partKey(term) === key))
  matchLink.hidden = !match
  if (!match) return
  matchLink.href = match.url
  one("use", matchLink).href.baseVal = one("use", matchLink).href.baseVal.split("#")[0] + "#" + match.icon
  one("strong", matchLink).textContent = match.title
  one("small", matchLink).textContent = match.hint
  return match
}

function listingSuggestion(reference, element) {
  if (!reference || reference.codes.length !== 1) return
  const code = reference.codes[0]
  const link = document.createElement("a")
  link.href = "/parts/?q=" + code
  link.textContent = "Find " + (reference.listing ? reference.listing + " · " : "") + code + " from the guide →"
  element.append(" ", link)
}

let offset = 0,
  results = [],
  pending
function render(row) {
  const lib = row.preferred ? "Preferred" : row.library_type[0].toUpperCase() + row.library_type.slice(1)
  const attrs = { Package: row.package, ...row.specs }
  const id = escapeText(row.lcsc),
    name = escapeText(row.model)
  const links = []
  const guide = guides[row.lcsc]
  if (guide) links.push('<a href="' + escapeText(guide[0]) + '">' + escapeText(guide[1]) + ' →</a>')
  const reference = guide ? '<a href="' + escapeText(guide[0]) + '">Guide ↗</a>' : ""
  return (
    '<div class="row"><button class="code" aria-expanded="false">' +
    id +
    '</button><button class="model" aria-expanded="false"><strong>' +
    name +
    "</strong><small>" +
    escapeText(row.manufacturer) +
    '</small></button><span class="package">' +
    escapeText(row.package || "—") +
    reference +
    '</span><span class="tag ' +
    (lib === "Extended" ? "" : "free") +
    '">' +
    escapeText(lib) +
    '</span><span class="price">' +
    money(row.price) +
    '</span><span class="stock">' +
    fmt(row.stock) +
    '</span><button class="view-history" type="button" aria-expanded="false" data-code="' +
    id +
    '" aria-label="View stock and price history for ' + name + ' (' + id + ')" title="View stock and price history">' +
    '<svg viewBox="0 0 20 20" aria-hidden="true"><path d="M2 3v14h16M5 12l4-5 3 3 5-6"/></svg>History</button>' +
    '<button class="openpart" aria-label="Specifications for ' +
    name +
    '" aria-expanded="false">+</button></div><div class="specrow" hidden><dl>' +
    Object.entries(attrs)
      .map(([k, v]) => "<div><dt>" + escapeText(k) + "</dt><dd>" + escapeText(v) + "</dd></div>")
      .join("") +
    "</dl><nav>" +
    links.join("") +
    '<button type="button" data-clip="' +
    name +
    '">Copy MPN</button><a href="https://pcbparts.dev/mcp/datasheet/' +
    id +
    '" target="_blank" rel="nofollow noopener">Datasheet ↗</a><a href="https://jlcpcb.com/partdetail/' +
    id +
    '" target="_blank" rel="noopener">JLCPCB ↗</a></nav></div>'
  )
}
async function submit(update = true) {
  const query = input.value.trim()
  if (!query) {
    input.focus()
    return
  }
  closeHistory()
  const params = { q: query, offset }
  for (const field of fields) if (field.value.trim()) params[field.name] = field.value.trim()
  for (const select of selectors) params[select.name] = select.value
  if (update) window.history.replaceState(null, "", "?" + new URLSearchParams(params))
  const reference = showReference(query)
  pending?.abort()
  pending = new AbortController()
  count.textContent = "Searching…"
  panels.setAttribute("aria-busy", "true")
  all(".page button,.down").forEach((x) => (x.disabled = true))
  try {
    const d = await findParts(params, pending.signal)
    closeHistory()
    for (const field of ["data_as_of", "prices_as_of"]) {
      const stamp = d[field]?.slice(0, 10)
      const date = one('[data-date="' + field + '"]')
      if (!stamp) {
        date.removeAttribute("datetime")
        date.textContent = "unavailable"
        continue
      }
      date.dateTime = stamp
      date.textContent = new Date(stamp + "T00:00Z").toLocaleDateString("en-US", {
        timeZone: "UTC", year: "numeric", month: "short", day: "numeric",
      })
    }
    results = d.results
    count.textContent = fmt(d.total) + (d.total === 1 ? " match" : " matches")
    panels.innerHTML = results.length
      ? '<div class="tablehead"><span>LCSC</span><span>Part number / maker</span><span>Package</span><span>Library</span><span>USD / pc</span><span>In stock</span></div>' +
        results.map(render).join("")
      : '<p class="noresult">No matches. Remove a filter or try a shorter part number.</p>'
    if (!results.length && reference) {
      const empty = one(".noresult", panels)
      empty.textContent = "No listings match this search and its filters."
      listingSuggestion(reference, empty)
    }
    one(".page span").textContent = results.length
      ? offset + 1 + "–" + (offset + results.length) + " of " + fmt(d.total)
      : ""
    one(".page").hidden = !offset && d.total <= results.length
    one("#prev").disabled = offset === 0
    one("#next").disabled = offset + 12 >= Math.min(10000, d.total)
    one(".down").disabled = !results.length
    if (!update && init.has("history")) {
      const code = init.get("history").toUpperCase()
      const control = all(".view-history", panels).find((button) => button.dataset.code === code)
      if (control) viewHistory(control)
      else rememberHistory(null)
    }
  } catch (error) {
    if (error.name === "AbortError") return
    panels.innerHTML = ""
    count.textContent = "Try another search"
    const message = document.createElement("p")
    message.className = "noresult"
    if (reference && error.message.startsWith("Strict search")) {
      count.textContent = "Catalog search"
      message.textContent = "Search by manufacturer part number or LCSC code for stock and pricing."
      listingSuggestion(reference, message)
    } else {
      message.textContent = error.message
    }
    panels.append(message)
    one(".page").hidden = true
    one(".page span").textContent = ""
  }
  panels.removeAttribute("aria-busy")
}
function example(q) {
  offset = 0
  filters.reset()
  input.value = q
  submit()
}
form.onsubmit = (e) => {
  e.preventDefault()
  offset = 0
  submit()
}
for (const choice of all(".tryparts button")) choice.onclick = () => example(choice.textContent)
for (const select of selectors)
  select.onchange = () => {
    offset = 0
    submit()
  }
filters.onsubmit = (e) => {
  e.preventDefault()
  offset = 0
  submit()
}
one(".clear").onclick = (e) => {
  e.preventDefault()
  filters.reset()
  offset = 0
  submit()
}
let activeHistory

function rememberHistory(code) {
  const url = new URL(location.href)
  if (code) url.searchParams.set("history", code)
  else url.searchParams.delete("history")
  if (url.href !== location.href) history.replaceState(null, "", url)
}

function closeHistory(restoreFocus = false) {
  if (!activeHistory) return
  const { control, panel, controller } = activeHistory
  activeHistory = null
  controller.abort()
  panel.remove()
  control.setAttribute("aria-expanded", "false")
  control.removeAttribute("aria-controls")
  rememberHistory(null)
  if (restoreFocus) control.focus({ preventScroll: true })
}

function expandSpecs(row, expanded) {
  row.classList.toggle("open", expanded)
  row.nextElementSibling.hidden = !expanded
  all("button:not(.view-history)", row).forEach((button) => button.setAttribute("aria-expanded", String(expanded)))
  one(".openpart", row).textContent = expanded ? "−" : "+"
}

async function viewHistory(control) {
  const row = control.closest(".row")
  const code = control.dataset.code
  if (activeHistory?.control === control) {
    closeHistory(true)
    return
  }
  closeHistory()
  expandSpecs(row, false)
  const controller = new AbortController()
  const panel = one("#result-history").content.firstElementChild.cloneNode(true)
  const status = one(".chart-status", panel)
  status.setAttribute("aria-busy", "true")
  activeHistory = { control, panel, controller }
  one("#chart-heading", panel).textContent = one(".model strong", row).textContent + " · " + code
  one(".close-chart", panel).onclick = () => closeHistory(true)
  row.nextElementSibling.after(panel)
  control.setAttribute("aria-expanded", "true")
  control.setAttribute("aria-controls", panel.id)
  rememberHistory(code)
  const rect = row.getBoundingClientRect()
  if (rect.top < 0 || panel.getBoundingClientRect().bottom > innerHeight) row.scrollIntoView({ block: "start" })
  try {
    const result = await fetch("/mcp/catalog/history?" + new URLSearchParams({ lcsc: code }), {
      signal: controller.signal,
    })
    if (!result.ok) throw new Error("No history response")
    const part = await result.json()
    if (controller.signal.aborted) return
    if (part.lcsc !== code || !Array.isArray(part.days)) throw new Error("No matching history")
    const observed = part.days.filter((day) => Number.isFinite(day.stock) || Number.isFinite(day.price))
    if (!observed.length) {
      status.textContent = "No stock or price observations are available for this part."
      return
    }
    status.hidden = observed.length > 1
    if (!status.hidden) status.textContent = "One observation so far. A trend will appear after the next recorded update."
    one(".chart-body", panel).hidden = false
    mountStockChart(part, controller.signal)
  } catch (error) {
    if (controller.signal.aborted) return
    status.hidden = false
    status.textContent = "Couldn’t load the history. "
    const retry = document.createElement("button")
    retry.type = "button"
    retry.textContent = "Try again"
    retry.onclick = () => {
      closeHistory(true)
      viewHistory(control)
    }
    status.append(retry)
  } finally {
    status.removeAttribute("aria-busy")
  }
}

document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && activeHistory && !e.defaultPrevented) closeHistory(true)
})

panels.onclick = (e) => {
  const row = e.target.closest(".row")
  if (!row || e.target.closest("a")) return
  const control = e.target.closest(".view-history")
  if (control) {
    viewHistory(control)
    return
  }
  if (row.contains(activeHistory?.control || null)) closeHistory()
  expandSpecs(row, !row.classList.contains("open"))
}
for (const btn of all(".page button"))
  btn.onclick = () => {
    offset = Math.max(0, offset + (btn.id === "next" ? 12 : -12))
    submit()
    one(".listarea").scrollIntoView()
  }
one(".down").onclick = () =>
  csvSave("pcbparts-search.csv", [
    ["LCSC", "MPN", "Manufacturer", "Package", "Library", "Price USD", "Stock"],
    ...results.map((row) => [
      row.lcsc,
      row.model,
      row.manufacturer,
      row.package,
      row.preferred ? "preferred" : row.library_type,
      row.price,
      row.stock,
    ]),
  ])
const init = new URLSearchParams(location.search)
input.value = init.get("q")?.trim() || input.value
for (const select of selectors)
  if ([...select.options].some((o) => o.value === init.get(select.name))) select.value = init.get(select.name)
for (const field of fields)
  if (init.get(field.name)?.trim()) {
    field.value = init.get(field.name).slice(0, field.maxLength)
    one("#more-filters").open = true
  }
offset = Math.min(9996, Math.max(0, parseInt(init.get("offset")) || 0))
submit(false)
