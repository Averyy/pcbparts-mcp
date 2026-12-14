;(function suppliers() {
  const $ = (id) => document.getElementById(id)
  for (const b of document.querySelectorAll("[data-copy]")) {
    let timer
    const label = b.textContent
    b.onclick = async () => {
      const el = $(b.dataset.copy)
      try {
        await navigator.clipboard.writeText(el.textContent)
        b.textContent = "Copied ✓"
      } catch {
        const range = document.createRange()
        range.selectNodeContents(el)
        getSelection().removeAllRanges()
        getSelection().addRange(range)
        b.textContent = "Selected"
      }
      clearTimeout(timer)
      timer = setTimeout(() => (b.textContent = label), 1500)
    }
  }
  const source = window.catalog
  const examples = ["C2863388", "C179396", "C14663"].map((code) => source?.parts?.[code]).filter(Boolean)
  const tools = { Mouser: "mouser_get_part", DigiKey: "digikey_get_part", JLCPCB: "jlc_get_part" }
  const panel = $("snapshot")
  const fmt = (n) => n.toLocaleString("en-US")
  const showDate = (stamp) =>
    stamp
      ? new Date(stamp.slice(0, 10) + "T00:00:00Z").toLocaleDateString("en-US", {
          month: "short",
          day: "numeric",
          year: "numeric",
          timeZone: "UTC",
        })
      : "date unavailable"
  const current = () => $("mpn").value.trim().toUpperCase()
  let found = null
  function catalogLink(key, text) {
    const link = document.createElement("a")
    link.href = "/parts/?" + new URLSearchParams({ q: key })
    link.textContent = text + " ↗"
    panel.replaceChildren(link)
  }
  function showSnapshot(row, n, dates) {
    const tiers = (row.tiers ?? []).filter(([qty, value]) => Number.isFinite(qty) && Number.isFinite(value))
    const tier = tiers.filter(([qty]) => qty <= n).at(-1)
    const price = tier?.[1] ?? row.price
    const stock = Number.isFinite(row.stock)
    const short = stock && n > row.stock
    const priced = Number.isFinite(price)
    const amount =
      tier || (n === 1 && priced)
        ? (n * price).toLocaleString("en-US", { style: "currency", currency: "USD" })
        : "—"
    const add = (parent, tag, style, value) => {
      const node = document.createElement(tag)
      if (style) node.className = style
      if (value != null) node.textContent = value
      parent.append(node)
      return node
    }
    panel.replaceChildren()
    const part = add(panel, "div", "part")
    const link = add(part, "a", "", row.lcsc + " ↗")
    link.href = "/parts/?" + new URLSearchParams({ q: row.lcsc })
    add(part, "span", "", row.manufacturer)
    add(part, "span", "", row.package)
    const summary = add(panel, "div", "summary")
    for (const [label, value, style] of [
      ["In stock", stock ? fmt(row.stock) : "—", short ? "short" : ""],
      [tier ? "Unit price" : "Single-unit price", priced ? `$${price.toFixed(4)}` : "—", ""],
      ["Est. parts cost", amount, ""],
    ]) {
      const column = add(summary, "div")
      add(column, "span", "", label)
      add(column, "strong", style, value)
    }
    if (tiers.length > 1) {
      const table = add(panel, "div", "tiers")
      table.setAttribute("role", "group")
      table.setAttribute("aria-label", "Set quantity to a price break")
      for (const item of tiers) {
        const [q, p] = item
        const button = add(table, "button", "", fmt(q) + "+")
        button.type = "button"
        button.title = "Set quantity to " + fmt(q)
        button.setAttribute("aria-label", `${button.title} at $${p.toFixed(4)} per piece`)
        button.setAttribute("aria-current", String(item === tier))
        add(button, "span", "", `$${p.toFixed(4)}`)
        button.onclick = () => {
          $("qty").value = q
          build()
          panel.querySelector("[aria-current=true]")?.focus({ preventScroll: true })
        }
      }
    }
    const stamps = add(panel, "div", "dates")
    add(stamps, "span", "", stock ? "Stock · " + showDate(dates.date) : "Stock unavailable")
    add(
      stamps,
      "span",
      "",
      priced
        ? "Prices (USD) · " + showDate(tier ? dates.tiersDate : dates.pricesDate)
        : "Pricing unavailable",
    )
    if (short)
      add(
        panel,
        "div",
        "notes",
        `${fmt(n - row.stock)} short.${tier ? " The estimate covers the full requested quantity." : ""}`,
      )
    if (!tier && priced && n > 1)
      add(panel, "div", "notes", "No quantity pricing in this result. Check price breaks through MCP.")
  }
  function build() {
    const pn = $("mpn").value.trim(),
      n = Number($("qty").value)
    const selected = Array.from(document.querySelectorAll("fieldset input:checked"), (el) => el.value)
    const issue =
      !/^[\x20-\x7e]{3,40}$/.test(pn) || pn.includes("|")
        ? "Enter one full part number (3–40 characters)."
        : /^C\d+$/i.test(pn)
          ? "Enter the manufacturer part number instead of an LCSC code."
          : !$("qty").checkValidity()
            ? "Choose a whole quantity from 1 to 1,000,000."
            : ""
    document.querySelector("[data-copy=prompt]").disabled = Boolean(issue) || !selected.length
    $("match").hidden = true
    panel.textContent = issue || ""
    if (issue) {
      $("prompt").textContent = issue
      return
    }
    const key = current()
    const example = examples.find((p) => p.mpn?.toUpperCase() === key)
    const match = found?.key === key ? found : null
    const part = example ?? match?.row
    const full = part
      ? [part.manufacturer, part.mpn, part.package && `(${part.package})`].filter(Boolean).join(" ")
      : pn
    const lookups = selected.map(
      (s) => `${s} with ${tools[s]}${s === "JLCPCB" && part ? ` (${part.lcsc}, live=true)` : ""}`,
    )
    const ask = {
      cost: "Report stock, minimum order, unit and total price, currency, datasheet and observation date. Include the cost of any extra pieces required by order multiples.",
      coverage:
        "List suppliers that can fill the order today. For each, show stock, minimum order, order multiples and observation date. If none can, show the shortfall or a split order. Mark unverified quantities as unknown.",
      breaks:
        "Show the applicable price tier and the next published price break. Compare actual order totals, including minimums and order multiples. Give unit prices, currency and observation date.",
    }[$("goal").value]
    const action = $("goal").value === "coverage" ? "Source" : "Price"
    $("prompt").textContent = !selected.length
      ? "Choose at least one supplier."
      : `${action} ${n} × ${full} using PCB Parts MCP.\n\n${lookups.join("\n")}\n\nVerify manufacturer, suffix and package. ${ask} Flag missing or inexact matches.`
    if (part) {
      showSnapshot(part, n, example ? source : match.dates)
      return
    }
    if (match?.busy) {
      panel.textContent = "Checking the catalog snapshot…"
      return
    }
    if (match?.message) {
      catalogLink(pn, "Review JLCPCB search results")
      panel.append(match.message)
      $("match").hidden = !match.retry
      return
    }
    panel.textContent =
      "Press Enter to check the full MPN. Only an exact, unique match adds a maker and package to the prompt."
    $("match").hidden = false
  }
  $("lookup").onsubmit = async (event) => {
    event.preventDefault()
    if ($("match").hidden) return
    const key = current()
    const pending = { key, busy: true }
    found = pending
    build()
    try {
      const response = await fetch("/mcp/catalog/search?" + new URLSearchParams({ q: $("mpn").value.trim() }))
      if (!response.ok) throw new Error()
      const d = await response.json()
      if (!Array.isArray(d.results) || !Number.isInteger(d.total)) throw new Error()
      if (found !== pending) return
      const matches = d.results.filter((r) => r.model?.toUpperCase() === key && r.lcsc)
      if (matches.length > 1 || d.total > d.results.length) {
        found = {
          key,
          message:
            "More than one listing may match. Check the manufacturer and package before selecting a part.",
        }
      } else if (!matches.length) {
        found = {
          key,
          message: "No exact MPN in this snapshot. Your assistant can still check the suppliers.",
        }
      } else {
        const item = matches[0]
        const known = source?.parts?.[item.lcsc]
        const same =
          known?.mpn?.toUpperCase() === key &&
          known.manufacturer === item.manufacturer &&
          known.package === item.package
        found = {
          key,
          row: same ? known : { ...item, mpn: item.model },
          dates: same ? source : { date: d.data_as_of, pricesDate: d.prices_as_of },
        }
      }
    } catch {
      if (found !== pending) return
      found = {
        key,
        message: "The catalog snapshot is unavailable. You can still copy the prompt.",
        retry: true,
      }
    }
    build()
  }
  document.querySelectorAll(".examples button").forEach(
    (b) =>
      (b.onclick = () => {
        $("mpn").value = b.textContent
        build()
      }),
  )
  $("goal").onchange = build
  document.querySelectorAll("main input").forEach((el) => (el.oninput = build))
  build()
})()
