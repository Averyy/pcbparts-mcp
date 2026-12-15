;(() => {
  const byId = (id) => document.getElementById(id)
  const pads = Array.from(document.querySelectorAll(".pin-board .pad"))
  const filters = Array.from(document.querySelectorAll("[data-filter]"))
  const query = byId("signal"),
    select = byId("pin-function"),
    next = byId("next-pin"),
    back = byId("back-pin")
  const normalize = (s) => s.trim().toUpperCase().replaceAll("−", "-").replace(/[ _]/g, "")
  let selected = pads[12],
    matches = pads,
    active = null
  function details(pad) {
    if (active === pad) return
    active = pad
    const { code, index, functions, note } = pad.dataset
    byId("pad-name").textContent = code
    byId("pad-no").textContent = "Pad " + index
    byId("pad-functions").textContent = functions
    byId("pad-note").textContent = note
    byId("pad-name").style.color = pad.classList.contains("fixed") ? "var(--gold)" : ""
  }
  function choose(pad, update = true) {
    selected = pad
    for (const p of pads) {
      p.tabIndex = p === pad ? 0 : -1
      p.setAttribute("aria-pressed", p === pad)
    }
    details(pad)
    if (update) {
      const url = new URL(location.href)
      url.hash = "pin-" + pad.dataset.index
      history.replaceState(null, "", url)
    }
    byId("pin-status").textContent = ""
  }
  function cycle(amount, focus = false) {
    if (!matches.length) return
    const i = matches.indexOf(selected)
    const chosen = matches[(i + amount + matches.length) % matches.length]
    choose(chosen)
    if (focus) chosen.focus({ preventScroll: true })
  }
  function filter() {
    const key = normalize(query.value)
    const group = select.value
    matches = pads.filter((p) => {
      const d = p.dataset
      if (group && !d.groups.split(" ").includes(group)) return false
      if (!key) return true
      if (key === "3.3V") return d.code === "3V3"
      if (key === "GND" || key === "GROUND") return d.code === "GND" || d.code === "EPAD"
      if (["STRAP", "STRAPPING", "BOOT"].includes(key)) return d.groups.split(" ").includes("boot")
      if (key === "SPI" || key === "FSPI") return d.groups.split(" ").includes("spi")
      if (/^(?:PAD|PIN|#)?\d+$/.test(key)) return Number(key.replace(/^\D+/, "")) === Number(d.index)
      if (/^(?:GPIO|IO)\d+$/.test(key)) return d.code === key.replace(/^IO/, "GPIO") || d.name === key
      return [d.name, d.code, d.functions, d.groups].some((v) => normalize(v).includes(key))
    })
    for (const b of filters) b.setAttribute("aria-pressed", b.dataset.filter === group)
    for (const p of pads) p.classList.toggle("hot", !!(group || key) && matches.includes(p))
    next.disabled = back.disabled = matches.length <= 1
    byId("match-total").textContent = group || key ? String(matches.length) : ""
    if (!matches.length) {
      byId("pin-status").textContent = "No match. Selection retained."
      return
    }
    if (!matches.includes(selected)) choose(matches[0])
    else details(selected)
    byId("pin-status").textContent = ""
  }
  function load() {
    const id = location.hash.match(/^#pin-(\d+)$/)
    const pad = id && pads[Number(id[1]) - 1]
    query.value = ""
    select.value = ""
    filter()
    choose(pad || pads[12], false)
    if (pad) byId("pinout").scrollIntoView({ block: "start" })
  }
  query.oninput = () => {
    select.value = ""
    filter()
  }
  query.onkeydown = (e) => {
    if (e.key === "Enter" || e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault()
      cycle(e.key === "ArrowUp" ? -1 : 1)
    }
    if (e.key === "Escape") {
      query.value = ""
      select.value = ""
      filter()
    }
  }
  select.onchange = () => {
    query.value = ""
    filter()
  }
  for (const b of filters)
    b.onclick = () => {
      query.value = ""
      select.value = select.value === b.dataset.filter ? "" : b.dataset.filter
      filter()
    }
  next.onclick = () => cycle(1)
  back.onclick = () => cycle(-1)
  for (const p of pads) {
    p.onpointerenter = (e) => {
      if (e.pointerType === "mouse") details(p)
    }
    p.onpointerleave = (e) => {
      if (e.pointerType === "mouse") details(selected)
    }
    p.onclick = () => {
      if (!matches.includes(p)) {
        query.value = ""
        select.value = ""
        filter()
      }
      choose(p)
    }
    p.onkeydown = (e) => {
      const which = { ArrowDown: 1, ArrowUp: -1, ArrowLeft: -1, ArrowRight: 1 }[e.key]
      if (which) {
        e.preventDefault()
        cycle(which, true)
      }
    }
  }
  byId("link-pin").onclick = async () => {
    const url = new URL(location.href)
    url.hash = "pin-" + selected.dataset.index
    try {
      await navigator.clipboard.writeText(url.href)
      byId("pin-status").textContent = "Link copied"
    } catch {
      window.prompt("Copy pin URL", url.href)
    }
  }
  window.addEventListener("hashchange", () => {
    if (location.hash.startsWith("#pin-")) load()
  })
  load()
})()
